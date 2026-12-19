"""Regenerate only the intended patch files against a fetched Ring snapshot."""

import argparse
import difflib
from pathlib import Path

from check import COMPONENT, PATCHED_FILES, ROOT, verify


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream", type=Path, required=True)
    args = parser.parse_args()
    verify(COMPONENT, args.upstream)
    patch = ""
    for name in sorted(PATCHED_FILES):
        original = args.upstream / name
        prefix = (
            f"a/custom_components/ring/{name}" if original.exists() else "/dev/null"
        )
        patch += "".join(
            difflib.unified_diff(
                original.read_text(encoding="utf-8").splitlines(True)
                if original.exists()
                else [],
                (COMPONENT / name).read_text(encoding="utf-8").splitlines(True),
                fromfile=prefix,
                tofile=f"b/custom_components/ring/{name}",
            )
        )
    destination = ROOT / "patches/restore-binary-sensors.patch"
    destination.write_text(patch, encoding="utf-8", newline="\n")
    print(f"Patch written: {destination} ({len(patch.splitlines())} lines)")


if __name__ == "__main__":
    main()
