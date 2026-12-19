"""Static offline check of the fork; stdlib only, runs on any Python >= 3.10.

Checks without network, without HA/Ring packages and without Python 3.14:
the delivered file set, Git blob hashes of the unpatched upstream files,
the patch against the fork (reverse application must reproduce the pinned
upstream hashes), manifest/platform/translation rules and the diff boundary
of ``check.verify`` plus Python syntax with the running interpreter.
Behaviour tests need Python >= 3.14.2: ``python -B scripts/check.py``.
"""

import ast
import hashlib
import json
from pathlib import Path
import re
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from check import ADDED_FILES, BRAND_ICON, COMPONENT, GENERATED_FILES, PATCHED_FILES, ROOT, files_in, verify  # noqa: E402

PATCH = ROOT / "patches/restore-binary-sensors.patch"
DELIVERED = {
    ".gitattributes",
    ".gitignore",
    ".github/workflows/upstream-ring.yml",
    "LICENSE.md",
    "README.md",
    "hacs.json",
    "tests/test_alarm.py",
    "patches/restore-binary-sensors.patch",
    "scripts/check.py",
    "scripts/make_patch.py",
    "scripts/static_check.py",
    "scripts/update.py",
    "tests/test_binary_sensor.py",
    "tests/test_maintenance.py",
    "tests/test_static_check.py",
    "upstream.lock.json",
}
HUNK = re.compile(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def blob_sha(content: bytes) -> str:
    return hashlib.sha1(
        b"blob " + str(len(content)).encode() + b"\0" + content
    ).hexdigest()


def parse_patch(text: str) -> dict[str, list[tuple[int, list[str], list[str]]]]:
    """Return {file: [(new_start, old_lines, new_lines), ...]}."""
    files: dict[str, list] = {}
    lines = text.splitlines(True)
    index = 0
    current = None
    while index < len(lines):
        line = lines[index]
        if line.startswith("+++ b/custom_components/ring/"):
            current = files.setdefault(line[len("+++ b/custom_components/ring/") :].strip(), [])
        elif line.startswith("@@"):
            match = HUNK.match(line)
            if match is None or current is None:
                raise ValueError(f"Malformed hunk header: {line!r}")
            old_count = int(match[2] if match[2] is not None else 1)
            new_count = int(match[4] if match[4] is not None else 1)
            old, new = [], []
            while len(old) < old_count or len(new) < new_count:
                index += 1
                body = lines[index]
                tag, content = body[0], body[1:]
                if tag in " -":
                    old.append(content)
                if tag in " +":
                    new.append(content)
                if tag not in " -+":
                    raise ValueError(f"Malformed hunk line: {body!r}")
            current.append((int(match[3]), old, new))
        index += 1
    return files


def reverse_apply(content: str, hunks) -> str:
    """Undo hunks exactly at their positions; any mismatch is an error."""
    lines = content.splitlines(True)
    offset = 0
    for new_start, old, new in hunks:
        start = max(new_start - 1, 0) + offset
        if lines[start : start + len(new)] != new:
            raise ValueError(f"Patch hunk at +{new_start} does not match the fork")
        lines[start : start + len(new)] = old
        offset += len(old) - len(new)
    return "".join(lines)


def main() -> int:
    errors: list[str] = []
    lock = json.loads((ROOT / "upstream.lock.json").read_bytes())

    # 1. Only intended fork files (no temp data, caches or bytecode).
    actual = {
        path.relative_to(ROOT).as_posix()
        for path in ROOT.rglob("*")
        if path.is_file() and ".git" not in path.relative_to(ROOT).parts
    }
    component_expected = {
        f"custom_components/ring/{name}"
        for name in set(lock["files"]) | ADDED_FILES | GENERATED_FILES | {BRAND_ICON}
    }
    unexpected = sorted(actual - DELIVERED - component_expected)
    missing = sorted((DELIVERED | component_expected) - actual)
    # Empty directories are no deliverable (file-based takeover keeps them);
    # every file, also below .hasec-tmp/ or __pycache__/, must be allowlisted.
    if unexpected:
        errors.append(f"Unexpected files in fork: {unexpected}")
    if missing:
        errors.append(f"Missing fork files: {missing}")

    if "hacs.json" in actual:
        hacs = json.loads((ROOT / "hacs.json").read_bytes())
        if hacs != {"name": "HA-Ring", "homeassistant": lock["tag"]}:
            errors.append("Unexpected HACS metadata or minimum HA version")

    # 2. Unpatched files are byte-identical to the pinned upstream.
    fork = files_in(COMPONENT)
    for name, sha in lock["files"].items():
        if name not in PATCHED_FILES and blob_sha(fork.get(name, b"")) != sha:
            errors.append(f"Unpatched upstream file changed: {name}")

    # 3. Patch consistency: touches exactly the declared files and, reversed,
    #    reproduces the pinned upstream Git blob hashes.
    base: dict[str, bytes] = {}
    try:
        hunks = parse_patch(PATCH.read_text(encoding="utf-8"))
        if set(hunks) != PATCHED_FILES:
            errors.append(f"Patch touches {sorted(hunks)}, expected {sorted(PATCHED_FILES)}")
        for name, file_hunks in hunks.items():
            original = reverse_apply(fork[name].decode("utf-8"), file_hunks).encode()
            if name in lock["files"]:
                if blob_sha(original) != lock["files"][name]:
                    errors.append(f"Patch inconsistent with pinned upstream: {name}")
                base[name] = original
            elif original:
                errors.append(f"New file not fully described by patch: {name}")
    except (ValueError, KeyError, IndexError) as error:
        errors.append(f"Patch check failed: {error}")

    # 4. Manifest, platforms, translations and diff boundary (check.verify)
    #    against the reconstructed upstream base in a self-removing temp dir.
    if not errors:
        with tempfile.TemporaryDirectory(
            prefix="ring-static-", ignore_cleanup_errors=True
        ) as temporary:
            upstream = Path(temporary)
            for name in lock["files"]:
                data = base.get(name, fork.get(name, b""))
                (upstream / name).parent.mkdir(parents=True, exist_ok=True)
                (upstream / name).write_bytes(data)
            try:
                verify(COMPONENT, upstream)
            except (ValueError, KeyError) as error:
                errors.append(f"Manifest/diff boundary: {error}")

    # 5. Python syntax with the available runtime (no bytecode written).
    python_files = sorted(
        path for path in ROOT.rglob("*.py") if ".git" not in path.relative_to(ROOT).parts
    )
    for path in python_files:
        try:
            ast.parse(path.read_bytes(), str(path))
        except SyntaxError as error:
            errors.append(f"Syntax error ({sys.version.split()[0]}): {error}")

    for error in errors:
        print(f"FAIL: {error}")
    if errors:
        return 1
    print(
        f"OK: {len(actual)} fork files, patch consistent with {lock['tag']}, "
        f"{len(python_files)} Python files parsed with Python {sys.version.split()[0]}. "
        "Behaviour tests need Python >=3.14.2 (scripts/check.py), not run here."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
