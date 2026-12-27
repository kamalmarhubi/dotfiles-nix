"""Render Lix closure differences as a human-readable change report."""

import argparse
import json
from pathlib import Path
import sys

from config_diff_files import compare_etc, print_file_changes


def signed_size(size):
    value = abs(size) / 1024
    for unit in ("KiB", "MiB", "GiB", "TiB", "PiB", "EiB"):
        if value < 1024 or unit == "EiB":
            amount = f"{value:.1f}".removesuffix(".0")
            return f"{'+' if size > 0 else '−'}{amount} {unit}"
        value /= 1024


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--darwin", nargs=2, type=Path, metavar=("ACTIVE", "BUILT"))
    args = parser.parse_args()
    packages = json.load(sys.stdin)["packages"]
    changes, unavailable = compare_etc(*args.darwin) if args.darwin else ([], [])
    print("− active configuration\n+ repository build")
    if packages and args.darwin:
        print("\nPackage changes (store-size deltas)")
    # Lix reports changed version sets, not complete before/after inventories.
    for name, change in sorted(packages.items()):
        before = change["versionsBefore"]
        after = change["versionsAfter"]
        size = change["sizeDelta"]
        # Match Lix's native 8 KiB size-reporting threshold.
        show_size = abs(size) >= 8 * 1024
        suffix = f" ({signed_size(size)})" if show_size else ""
        print(f"\n{name}{suffix}")
        for marker, versions in (("−", before), ("+", after)):
            for version in sorted(versions):
                print(f"  {marker} {version or 'ε'}")
    print_file_changes("Managed /etc files", changes, unavailable)
    if not packages and not changes and not unavailable:
        print("No package version or managed-file changes reported." if args.darwin else
              "No package version changes reported.")


if __name__ == "__main__":
    main()
