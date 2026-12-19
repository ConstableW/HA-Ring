"""Check the fork without installing or contacting Home Assistant."""

import argparse
import ast
import importlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components/ring"
ADDED_FILES = {
    "alarm_client.py", "alarm_control_panel.py", "alarm_entities.py",
    "binary_sensor.py", "groups.py", "subentries.py", "translations/de.json",
}
PATCHED_FILES = ADDED_FILES | {
    "__init__.py", "config_flow.py", "const.py", "coordinator.py",
    "button.py", "camera.py", "entity.py", "light.py", "siren.py", "switch.py",
    "event.py", "manifest.json", "number.py", "sensor.py", "strings.json",
}
BRAND_ICON = "brand/icon.png"
GENERATED_FILES = {"translations/en.json"}


def files_in(directory: Path) -> dict[str, bytes]:
    """Read package files, ignoring interpreter caches."""
    return {
        path.relative_to(directory).as_posix(): path.read_bytes()
        for path in directory.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }


def verify(component: Path, upstream: Path | None = None) -> None:
    """Validate syntax, packaging and the boundary of the upstream patch."""
    files = files_in(component)
    if not files:
        raise ValueError(f"Empty component: {component}")
    for name, content in files.items():
        if name.endswith(".py"):
            compile(content, str(component / name), "exec")
        elif name.endswith(".json"):
            json.loads(content)

    icon = files.get(BRAND_ICON, b"")
    if (
        not icon.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
        or icon[16:24] != (256).to_bytes(4, "big") * 2
        or icon[25:26] != b"\x06"  # RGBA
    ):
        raise ValueError("Expected a 256x256 RGBA PNG at brand/icon.png")
    manifest = json.loads(files["manifest.json"])
    if manifest["domain"] != "ring" or not manifest.get("version"):
        raise ValueError("Custom component requires domain ring and a version")
    if manifest["requirements"] != ["ring-doorbell==0.10.0"]:
        raise ValueError("ring-doorbell changed: review compatibility before updating")
    tree = ast.parse(files["const.py"])
    platforms = next(
        node.value.elts
        for node in tree.body
        if isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "PLATFORMS" for t in node.targets)
    )
    if not {"BINARY_SENSOR", "EVENT", "ALARM_CONTROL_PANEL"} <= {p.attr for p in platforms}:
        raise ValueError("Binary sensor and event platforms must both be registered")
    translations = json.loads(files["translations/en.json"])
    if translations["entity"]["binary_sensor"]["ding"]["name"] != "Ding":
        raise ValueError("Missing historical Ding translation")
    if "[%key:" in files["translations/en.json"].decode():
        raise ValueError("Unresolved runtime translation reference")

    if upstream is not None:
        base = files_in(upstream)
        changed = {name for name in base if files.get(name) != base[name]}
        added = files.keys() - base.keys()
        if changed != PATCHED_FILES - ADDED_FILES or added != (
            ADDED_FILES | GENERATED_FILES | {BRAND_ICON}
        ):
            raise ValueError(
                f"Unexpected upstream diff: changed={changed}, added={added}"
            )
        original_manifest = json.loads(base["manifest.json"])
        original_manifest.update(
            codeowners=["@ConstableW"],
            documentation="https://github.com/ConstableW/HA-Ring",
            issue_tracker="https://github.com/ConstableW/HA-Ring/issues",
        )
        original_manifest["requirements"] = ["ring-doorbell==0.10.0"]
        if {k: v for k, v in manifest.items() if k != "version"} != original_manifest:
            raise ValueError("Unexpected fork manifest metadata or upstream changes")
        original = ast.parse(base["const.py"])
        old = next(node.value.elts for node in original.body
                   if isinstance(node, ast.Assign) and node.targets[0].id == "PLATFORMS")
        if [p.attr for p in platforms] != [
            "ALARM_CONTROL_PANEL", "BINARY_SENSOR", *(p.attr for p in old)
        ]:
            raise ValueError("Unexpected platform changes")
        strings = json.loads(files["strings.json"])
        classes = strings.pop("config_subentries")
        if classes != translations["config_subentries"] or classes != {
            "device_class": {"entry_type": "Device class"}
        }:
            raise ValueError("Missing or inconsistent device class label")
        options = strings.pop("options")
        german = json.loads(files["translations/de.json"])["options"]
        fields = {
            "domains", "binary_sensor_reset_seconds",
            "prefix_camera", "prefix_chime", "prefix_intercom", "prefix_contact",
            "prefix_motion", "prefix_water", "prefix_smoke", "prefix_keypad",
            "prefix_alarm", "prefix_other",
        }
        if options != translations["options"] or any(
            set(language["step"]["init"]["data"]) != fields
            for language in (options, german)
        ):
            raise ValueError("Missing or inconsistent options")
        if strings["entity"]["number"].pop("binary_sensor_reset_seconds") != {
            "name": "Motion and ding reset time"
        }:
            raise ValueError("Missing device reset translation")
        if strings["entity"].pop("binary_sensor") != {
            "ding": {"name": "Ding"}
        } or strings != json.loads(base["strings.json"]):
            raise ValueError("Strings changed beyond restoring the Ding name")
    print(
        f"Syntax/JSON/manifest/platforms/translations OK ({len(files)} files)",
        flush=True,
    )


def import_if_available(component: Path, required: bool) -> None:
    """Use real dependencies only; isolated tests do not count as an HA import."""
    if sys.version_info < (3, 14, 2) or not all(
        importlib.util.find_spec(name) for name in ("homeassistant", "ring_doorbell")
    ):
        message = (
            "Real HA import unavailable: needs Python >=3.14.2 and HA/Ring dependencies"
        )
        if required:
            raise RuntimeError(message)
        print(f"SKIP: {message}", flush=True)
        return
    sys.path.insert(0, str(component.parent.parent))
    for path in sorted(component.glob("*.py")):
        name = "custom_components.ring"
        if path.stem != "__init__":
            name += f".{path.stem}"
        importlib.import_module(name)
    print("Real HA imports OK", flush=True)


def main() -> None:
    """Run the quick, targeted checks in one command."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--component", type=Path, default=COMPONENT)
    parser.add_argument("--upstream", type=Path)
    parser.add_argument("--require-ha-import", action="store_true")
    args = parser.parse_args()
    if sys.version_info < (3, 14, 2):
        parser.error("Core 2026.12.2 requires Python >=3.14.2")
    component = args.component.resolve()
    verify(component, args.upstream)
    import_if_available(component, args.require_ha_import)
    # System temp outside the project tree; removed on success and on failure.
    with tempfile.TemporaryDirectory(
        prefix="ring-check-", ignore_cleanup_errors=True
    ) as temporary:
        run_tests(component, temporary)


def run_tests(component: Path, temporary: str) -> None:
    """Run the isolated tests with all temporary files below ``temporary``."""
    environment = {
        **os.environ,
        "RING_COMPONENT_DIR": str(component),
        "PYTHONDONTWRITEBYTECODE": "1",
        "TEMP": temporary,
        "TMP": temporary,
        "TMPDIR": temporary,
    }
    subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "unittest",
            "discover",
            "-s",
            str(ROOT / "tests"),
            "-v",
        ],
        cwd=ROOT,
        env=environment,
        check=True,
    )


if __name__ == "__main__":
    main()
