"""Build and check a candidate from Core's Ring directory; never install or push."""

import argparse
from datetime import datetime, timezone
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.parse import quote
from urllib.request import Request, urlopen

from check import BRAND_ICON, COMPONENT, ROOT, files_in, verify

API = "https://api.github.com/repos/home-assistant/core"
RAW = "https://raw.githubusercontent.com/home-assistant/core"
RING_PATH = "homeassistant/components/ring"
REFERENCE = re.compile(r"\[%key:([^%]+)%\]")


def blob_sha(content: bytes) -> str:
    """Check the same Git blob identity recorded by the GitHub contents API."""
    return hashlib.sha1(
        b"blob " + str(len(content)).encode() + b"\0" + content
    ).hexdigest()


def fetch(url: str) -> bytes:
    """Fetch public sources with a bounded wait; authentication is unnecessary."""
    request = Request(
        url, headers={"User-Agent": "ring-custom-component-upstream-check"}
    )
    with urlopen(request, timeout=30) as response:
        return response.read()


class Sources:
    """Read either an immutable upstream commit or a hash-checked offline snapshot."""

    def __init__(self, commit: str, source_dir: Path | None) -> None:
        self.commit = commit
        self.source_dir = source_dir
        self.hashes: dict[str, str] = {}

    def read(self, path: str) -> bytes:
        if self.source_dir is not None:
            content = (self.source_dir / path).read_bytes()
        else:
            content = fetch(f"{RAW}/{self.commit}/{path}")
        self.hashes[path] = blob_sha(content)
        return content

    def ring_files(self, path: str = RING_PATH) -> dict[str, bytes]:
        if self.source_dir is not None:
            return {
                f"{RING_PATH}/{name}": self.read(f"{RING_PATH}/{name}")
                for name in files_in(self.source_dir / RING_PATH)
            }
        entries = json.loads(fetch(f"{API}/contents/{path}?ref={self.commit}"))
        result = {}
        for entry in entries:
            if entry["path"] != f"{path}/{entry['name']}" or "/" in entry["name"]:
                raise ValueError("Unexpected source path from GitHub")
            if entry["type"] == "dir":
                result.update(self.ring_files(entry["path"]))
            elif entry["type"] == "file":
                content = self.read(entry["path"])
                if blob_sha(content) != entry["sha"]:
                    raise ValueError(f"GitHub blob hash mismatch: {entry['path']}")
                result[entry["path"]] = content
            else:
                raise ValueError(f"Unsupported source type: {entry['type']}")
        return result


def english_translation(strings: dict, sources: Sources) -> dict:
    """Resolve Core build-time references for HA's custom-component runtime loader."""
    documents = {f"{RING_PATH}/strings.json": strings}

    def resolve(value, trail: tuple[str, ...] = ()):
        if isinstance(value, dict):
            return {key: resolve(item, trail) for key, item in value.items()}
        if not isinstance(value, str):
            return value

        def substitute(match: re.Match) -> str:
            reference = match[1]
            if reference in trail:
                raise ValueError(f"Cyclic translation reference: {reference}")
            parts = reference.split("::")
            if parts[0] == "common":
                path, keys = "homeassistant/strings.json", ["common", *parts[1:]]
            elif parts[0] == "component" and re.fullmatch(r"[a-z0-9_]+", parts[1]):
                path = f"homeassistant/components/{parts[1]}/strings.json"
                keys = parts[2:]
            else:
                raise ValueError(f"Unsupported translation reference: {reference}")
            if path not in documents:
                documents[path] = json.loads(sources.read(path))
            result = documents[path]
            for key in keys:
                result = result[key]
            resolved = resolve(result, (*trail, reference))
            if not isinstance(resolved, str):
                raise ValueError(f"Translation reference is not text: {reference}")
            return resolved

        return REFERENCE.sub(substitute, value)

    return resolve(strings)


def write_json(path: Path, data: dict) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def build(args, report: dict) -> None:
    """Fetch a candidate, apply the isolated patch and run targeted checks."""
    lock = json.loads((ROOT / "upstream.lock.json").read_bytes())
    ref = args.ref or lock["tag"]
    commit = lock["commit"]
    if args.ref is not None:
        if ref == "latest":
            ref = json.loads(fetch(f"{API}/releases/latest"))["tag_name"]
        commit = json.loads(fetch(f"{API}/commits/{quote(ref, safe='')}"))["sha"]
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Upstream did not resolve to an immutable commit")
    report.update(ref=ref, commit=commit)
    sources = Sources(commit, args.source_dir)
    contents = sources.ring_files()
    hashes = {
        path.removeprefix(RING_PATH + "/"): blob_sha(data)
        for path, data in contents.items()
    }
    report["files"] = hashes
    if commit == lock["commit"] and hashes != lock["files"]:
        raise ValueError("Pinned upstream files differ from upstream.lock.json")

    output = args.output
    candidate = output / "candidate"
    base = output / "upstream/custom_components/ring"
    component = candidate / "custom_components/ring"
    for path, data in contents.items():
        relative = path.removeprefix(RING_PATH + "/")
        for directory in (component, base):
            destination = directory / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(data)

    # An isolated Git repository keeps git apply independent of any parent checkout.
    subprocess.run(["git", "init", "--quiet", str(candidate)], check=True)
    patch = ROOT / "patches/restore-binary-sensors.patch"
    command = ["git", "-c", "core.autocrlf=false", "apply", "--whitespace=error"]
    dry_run = subprocess.run(
        [*command, "--check", str(patch)], cwd=candidate, capture_output=True, text=True
    )
    (output / "patch-check.txt").write_text(
        dry_run.stdout + dry_run.stderr, encoding="utf-8"
    )
    dry_run.check_returncode()
    subprocess.run([*command, str(patch)], cwd=candidate, check=True)

    translation = english_translation(
        json.loads((component / "strings.json").read_bytes()), sources
    )
    (component / "translations").mkdir(exist_ok=True)
    write_json(component / "translations/en.json", translation)
    translation_hashes = {
        path: sha
        for path, sha in sources.hashes.items()
        if not path.startswith(RING_PATH + "/")
    }
    report["translation_sources"] = translation_hashes
    if commit == lock["commit"] and translation_hashes != lock["translation_sources"]:
        raise ValueError("Pinned translation sources differ from upstream.lock.json")
    # The local binary icon is independent of the upstream text patch.
    (component / BRAND_ICON).parent.mkdir(exist_ok=True)
    (component / BRAND_ICON).write_bytes((COMPONENT / BRAND_ICON).read_bytes())
    verify(component, base)

    current_files = files_in(COMPONENT)
    candidate_files = files_in(component)
    diff = "".join(
        "".join(
            difflib.unified_diff(
                current_files.get(name, b"").decode().splitlines(True),
                candidate_files.get(name, b"").decode().splitlines(True),
                fromfile=f"current/{name}",
                tofile=f"candidate/{name}",
            )
        )
        for name in sorted(current_files.keys() | candidate_files.keys())
        if name != BRAND_ICON
    )
    (output / "candidate.diff").write_text(diff, encoding="utf-8", newline="\n")
    if commit == lock["commit"] and current_files != candidate_files:
        raise ValueError("Checked-in fork is not reproducible from its pinned patch")
    check_command = [
        sys.executable,
        "-B",
        str(ROOT / "scripts/check.py"),
        "--component",
        str(component),
        "--upstream",
        str(base),
    ]
    if args.require_ha_import:
        check_command.append("--require-ha-import")
    checked = subprocess.run(
        check_command,
        cwd=ROOT,
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    (output / "checks.txt").write_text(
        checked.stdout + checked.stderr, encoding="utf-8"
    )
    print(checked.stdout + checked.stderr, flush=True)
    checked.check_returncode()
    report["status"] = "passed"
    report["changed_from_checked_in"] = bool(diff)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--ref", help="Core tag, branch, SHA, or latest (latest stable release)"
    )
    parser.add_argument(
        "--source-dir", type=Path, help="Offline Core snapshot; pinned version only"
    )
    parser.add_argument(
        "--output", type=Path, help="Fresh output directory outside the project folder (default: system temp)"
    )
    parser.add_argument("--require-ha-import", action="store_true")
    args = parser.parse_args()
    if args.source_dir is not None and args.ref is not None:
        parser.error("--source-dir is only supported for the pinned upstream")
    # Reports are kept for review, so they live outside the project tree.
    # The project folder is the directory containing the fork (ring-fork/..).
    project = ROOT.parent.resolve()
    output = (args.output or Path(tempfile.gettempdir())).resolve()
    if output.is_relative_to(project) or project.is_relative_to(output):
        parser.error(
            f"--output must be outside the project folder {project} "
            "(without --output: set TEMP/TMP to a directory outside it)"
        )
    if args.output is None:
        args.output = Path(tempfile.mkdtemp(prefix="ring-update-")).resolve()
    else:
        # Never overwrite an earlier run.
        output.mkdir(parents=True, exist_ok=False)
        args.output = output
    report = {
        "status": "failed",
        "requested_ref": args.ref or "pinned",
        "time_utc": datetime.now(timezone.utc).isoformat(),
    }
    try:
        build(args, report)
    except Exception as error:
        report["error"] = f"{type(error).__name__}: {error}"
        print(report["error"], file=sys.stderr)
        return 1
    finally:
        write_json(args.output / "report.json", report)
        print(f"Report/artifacts: {args.output}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
