"""Render Lix closure differences as a human-readable change report."""

import json
import sys


def signed_size(size):
    value = abs(size) / 1024
    for unit in ("KiB", "MiB", "GiB", "TiB", "PiB", "EiB"):
        if value < 1024 or unit == "EiB":
            amount = f"{value:.1f}".removesuffix(".0")
            return f"{'+' if size > 0 else '−'}{amount} {unit}"
        value /= 1024


def main():
    packages = json.load(sys.stdin)["packages"]
    print("− active configuration\n+ repository build")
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
    if not packages:
        print("No package version changes reported.")


if __name__ == "__main__":
    main()
