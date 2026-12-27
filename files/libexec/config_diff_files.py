"""Compare managed payloads without traversing live symlink targets."""

import hashlib
import json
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


def home_entries(generation):
    with (generation / "putter.json").open() as source:
        manifest = json.load(source)
    if manifest.get("version") != "1" or not isinstance(manifest.get("files"), list):
        raise ValueError("unsupported Home Manager manifest")
    root = (generation / "home-files").resolve(strict=True)
    entries, unavailable = {}, {}
    for entry in manifest["files"]:
        target = entry["target"]
        path = Path(entry["source"])
        if not Path(target).is_absolute() or ".." in Path(target).parts:
            raise ValueError("invalid Home Manager destination")
        if target in entries or target in unavailable:
            raise ValueError("duplicate Home Manager destination")
        action = entry.get("action")
        if action is not None:
            reason = ("recursive Home Manager declarations are not supported" if
                      action.get("type") == "recursive_symlink" else "unsupported Home Manager action")
            unavailable[target] = reason
            continue
        if not path.is_relative_to(root) or ".." in path.parts:
            raise ValueError("Home Manager source is outside home-files")
        prefix = root
        for part in path.relative_to(root).parts[:-1]:
            prefix /= part
            if prefix.is_symlink():
                unavailable[target] = "source crosses a symlinked directory"
                break
        else:
            entries[target] = path
    return entries, unavailable


def compare_home(before, after, store=Path("/nix/store")):
    try:
        old, old_unavailable = home_entries(before)
        new, new_unavailable = home_entries(after)
        unavailable = old_unavailable | new_unavailable
        # A recursive declaration on either side also makes descendant placement
        # changes ambiguous. Do not turn them into misleading additions/removals.
        for entries in (old, new):
            for target in list(entries):
                if any(Path(target).is_relative_to(parent) for parent in unavailable):
                    del entries[target]
        changes, errors = compare_entries(old, new, store)
        return changes, sorted(unavailable.items()) + errors
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        reason = error.strerror if isinstance(error, OSError) else str(error)
        return [], [("Home Manager", "manifest unavailable or unsupported: " + reason)]


def darwin_home(system, username):
    with (system / "config-home-generations.json").open() as source:
        metadata = json.load(source)
    if metadata.get("version") != 1:
        raise ValueError("unsupported Home Manager generation metadata")
    user = metadata["users"][username]
    if user["username"] != username:
        raise ValueError("Home Manager username does not match")
    return Path(user["generation"]), Path(user["homeDirectory"])


def display_path(path):
    # Keep terminal controls in filenames from becoming output instructions.
    return "".join(char if char.isprintable() else repr(char)[1:-1] for char in path)


def print_file_changes(title, changes, unavailable, home=None):
    if not changes and not unavailable:
        return
    print(f"\n{title}")
    for status, target, reasons in changes:
        if home and Path(target).is_relative_to(home):
            target = "~/" + Path(target).relative_to(home).as_posix()
        suffix = f"  [{', '.join(reasons)}]" if reasons else ""
        print(f"  {status} {display_path(target)}{suffix}")
    for target, reason in unavailable:
        if home and Path(target).is_relative_to(home):
            target = "~/" + Path(target).relative_to(home).as_posix()
        print(f"  ? {display_path(target)}  [comparison unavailable: {display_path(reason)}]")
