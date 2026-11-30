"""Offline advisory for configured local Git inputs; never interpret backend args."""

import json
import sys
from collections import deque
from datetime import datetime, timezone
from pathlib import Path


class LockGraph:
    def __init__(self, path):
        data = json.loads(path.read_text())
        if data["version"] != 7:
            raise ValueError(f"unsupported lockfile version {data['version']}")
        self.nodes = data["nodes"]
        self.root = data["root"]
        self.nodes[self.root]

    def resolve(self, node, name, active=frozenset()):
        edge = (node, name)
        if edge in active:
            raise ValueError("cyclic follows reference")
        ref = self.nodes[node].get("inputs", {})[name]
        if isinstance(ref, str):
            self.nodes[ref]
            return ref
        if not isinstance(ref, list):
            raise ValueError("invalid input reference")
        target = self.root
        for part in ref:
            target = self.resolve(target, part, active | {edge})
        return target

    def identity(self, node):
        data = self.nodes[node]
        # Timestamps and revision counts do not identify a different source.
        locked = {k: v for k, v in data.get("locked", {}).items()
                  if k not in {"lastModified", "revCount"}}
        return {"locked": locked, "flake": data.get("flake", True)}


def differences(outer, selected, local):
    queue = deque([(selected, local.root, ())])
    seen = set()
    changes = []
    while queue:
        left, right, path = queue.popleft()
        if (left, right) in seen:
            continue
        seen.add((left, right))
        # The overridden input's own identity intentionally differs.
        if path and outer.identity(left) != local.identity(right):
            changes.append(("/".join(path), outer.nodes[left], local.nodes[right]))
        left_inputs = outer.nodes[left].get("inputs", {})
        right_inputs = local.nodes[right].get("inputs", {})
        for name in sorted(left_inputs.keys() | right_inputs.keys()):
            child_path = path + (name,)
            if name not in left_inputs or name not in right_inputs:
                changes.append(("/".join(child_path),
                                "present" if name in left_inputs else "absent",
                                "present" if name in right_inputs else "absent"))
            else:
                queue.append((outer.resolve(left, name), local.resolve(right, name), child_path))
    return changes


def pin_label(node, other):
    if isinstance(node, str):
        return node
    locked = node.get("locked", {})
    timestamp = locked.get("lastModified")
    date = "unknown" if timestamp is None else datetime.fromtimestamp(timestamp, timezone.utc).date().isoformat()
    revision = locked.get("rev")
    if revision is None:
        return date
    other_revision = other.get("locked", {}).get("rev", "")
    # Do not hide a difference between revisions sharing a short prefix.
    if revision == other_revision or revision[:8] != other_revision[:8]:
        revision = revision[:8]
    return f"{date} ({revision})"


def change_details(left, right):
    if isinstance(left, str):
        return []
    left = {**left.get("locked", {}), "flake": left.get("flake", True)}
    right = {**right.get("locked", {}), "flake": right.get("flake", True)}
    fields = (left.keys() | right.keys()) - {"rev", "lastModified", "revCount"}
    # A new revision normally also changes its hash; showing both adds noise.
    if left.get("rev") != right.get("rev"):
        fields.discard("narHash")
    return [(key, left.get(key), right.get(key)) for key in sorted(fields)
            if left.get(key) != right.get(key)]


def print_warning(name, outer_path, local_path, changes):
    labels = [outer_path.parent.name, local_path.parent.name]
    if labels[0] == labels[1]:
        labels = [str(outer_path.parent), str(local_path.parent)]
    print(f"config: warning: dependency pins differ for local Git input {name!r}.", file=sys.stderr)
    for label, path in zip(labels, (outer_path, local_path)):
        print(f"  {label}: {path}", file=sys.stderr)
    rows = [("Dependency", *labels)] + [
        (path, pin_label(left, right), pin_label(right, left)) for path, left, right in changes
    ]
    widths = [max(len(row[column]) for row in rows) for column in range(3)]
    print(file=sys.stderr)
    for row in rows:
        print("  " + "    ".join(value.ljust(width) for value, width in zip(row, widths)).rstrip(),
              file=sys.stderr)
    for path, left, right in changes:
        for field, before, after in change_details(left, right):
            print(f"\n  {path} ({field}):", file=sys.stderr)
            for label, value in zip(labels, (before, after)):
                print(f"    {label}: {json.dumps(value)}", file=sys.stderr)
    print("\nDates are source modification dates (UTC), not lockfile update dates.\n"
          "Recorded pins only; invocation overrides and update flags are not inspected.\n"
          "Continuing without changing either lockfile.", file=sys.stderr)


def main():
    manifest_path, outer_path = map(Path, sys.argv[1:])
    try:
        inputs = json.loads(manifest_path.read_text())
        outer = LockGraph(outer_path)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(f"config: lockfile comparison unavailable: {error}; continuing.", file=sys.stderr)
        return
    for name, checkout in sorted(inputs.items()):
        local_path = Path(checkout) / "flake.lock"
        try:
            local = LockGraph(local_path)
            changes = differences(outer, outer.resolve(outer.root, name), local)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
            print(f"config: lockfile comparison unavailable for {name!r}: {error}; continuing.",
                  file=sys.stderr)
            continue
        if not changes:
            continue
        print_warning(name, outer_path, local_path, changes)


if __name__ == "__main__":
    main()
