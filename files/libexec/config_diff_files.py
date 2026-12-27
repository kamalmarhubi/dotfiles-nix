"""Compare managed payloads without traversing live symlink targets."""

import hashlib
import os
from pathlib import Path
import stat


def payload(path):
    mode = path.lstat().st_mode
    if stat.S_ISLNK(mode):
        return ("link", os.readlink(path))
    if stat.S_ISREG(mode):
        with path.open("rb") as source:
            digest = hashlib.file_digest(source, "sha256").digest()
        return ("file", bool(mode & 0o111), digest)
    if stat.S_ISDIR(mode):
        return ("directory", tuple((child.name, payload(child)) for child in sorted(path.iterdir())))
    raise ValueError("unsupported file type")


def managed_payload(path, store):
    if not path.is_symlink():
        return payload(path)  # Home Manager may copy a file to adjust its mode.
    target = os.readlink(path)
    source = Path(os.path.normpath(path.parent / target))
    if not source.is_relative_to(store):
        return ("link", target)
    # Only the outer manager-created link is transport. Payload links stay opaque,
    # including directory prefixes, which lstat on the final component would follow.
    relative = source.relative_to(store).parts
    prefix = store
    for index, part in enumerate(relative):
        prefix /= part
        if prefix.is_symlink() and index < len(relative) - 1:
            return ("link", os.readlink(prefix), relative[index + 1:])
    return payload(source)


def compare_entries(before, after, store=Path("/nix/store")):
    changes, unavailable = [], []
    for target in sorted(before.keys() | after.keys()):
        try:
            old = managed_payload(before[target], store) if target in before else None
            new = managed_payload(after[target], store) if target in after else None
            if old == new:
                continue
            reasons = []
            if old is None:
                status = "A"
            elif new is None:
                status = "D"
            else:
                status = "M"
                if old[0] != new[0]:
                    reasons = ["type"]
                elif old[0] == "file":
                    if old[1] != new[1]:
                        reasons.append("executable bit")
                    if old[2] != new[2]:
                        reasons.append("content")
                else:
                    reasons = ["link target" if old[0] == "link" else "directory contents"]
            changes.append((status, target, reasons))
        except (OSError, ValueError) as error:
            unavailable.append((target, error.strerror if isinstance(error, OSError) else str(error)))
    return changes, unavailable


def etc_entries(system):
    root = (system / "etc").resolve(strict=True)  # Known system-output indirection.
    entries = {}

    def visit(directory):
        for child in sorted(directory.iterdir()):
            if child.is_symlink() or not child.is_dir():
                entries["/etc/" + child.relative_to(root).as_posix()] = child
            else:
                visit(child)

    visit(root)
    return entries


def compare_etc(before, after, store=Path("/nix/store")):
    try:
        return compare_entries(etc_entries(before), etc_entries(after), store)
    except (OSError, ValueError) as error:
        return [], [("/etc", error.strerror if isinstance(error, OSError) else str(error))]


def display_path(path):
    # Keep terminal controls in filenames from becoming output instructions.
    return "".join(char if char.isprintable() else repr(char)[1:-1] for char in path)


def print_file_changes(title, changes, unavailable):
    if not changes and not unavailable:
        return
    print(f"\n{title}")
    for status, target, reasons in changes:
        suffix = f"  [{', '.join(reasons)}]" if reasons else ""
        print(f"  {status} {display_path(target)}{suffix}")
    for target, reason in unavailable:
        print(f"  ? {display_path(target)}  [comparison unavailable: {display_path(reason)}]")
