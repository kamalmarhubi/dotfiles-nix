"""Render Lix closure differences as a human-readable change report."""

import argparse
import json
import os
from pathlib import Path
import sys

from config_diff_files import compare_etc, compare_home, darwin_home, print_file_changes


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
    parser.add_argument("--home", nargs=2, type=Path, metavar=("ACTIVE", "BUILT"))
    parser.add_argument("--active-home")
    args = parser.parse_args()
    packages = json.load(sys.stdin)["packages"]
    changes, unavailable = compare_etc(*args.darwin) if args.darwin else ([], [])
    home_changes, home_unavailable = [], []
    home = Path.home()
    if args.home:
        home_changes, home_unavailable = compare_home(*args.home)
    elif args.darwin:
        try:
            candidate, home = darwin_home(args.darwin[1], os.environ["USER"])
            if not args.active_home:
                raise ValueError("no activated Home Manager generation found")
            home_changes, home_unavailable = compare_home(Path(args.active_home), candidate)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            home_unavailable = [("Home Manager", "generation unavailable: " + str(error))]
    print("− active configuration\n+ repository build")
    if packages and (args.darwin or args.home):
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
    print_file_changes("Managed Home Manager files (D = no longer managed)",
                       home_changes, home_unavailable, home)
    if not packages and not changes and not unavailable and not home_changes and not home_unavailable:
        print("No package version or managed-file changes reported." if args.darwin or args.home else
              "No package version changes reported.")


if __name__ == "__main__":
    main()
