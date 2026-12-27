"""Show gains and regressions on matching Bissolux Evals task sets."""
import argparse
import json
from pathlib import Path
import sys
from evals import unique
from suite import CASES, VERSION

INDEX = {case.id: case.domain for case in CASES}


def read(path):
    if path.stat().st_size > 1_000_000:
        raise ValueError
    doc = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    if doc["version"] != VERSION or doc["mode"] not in ("run", "score") or type(doc["rasengan"]) is not bool:
        raise ValueError
    items = {}
    for entry in doc["items"]:
        key, status = entry["id"], entry["status"]
        if key in items or key not in INDEX or status not in ("passed", "mismatch", "invalid_call"):
            raise ValueError
        items[key] = status == "passed"
    domains = {INDEX[k] for k in items}
    if not items or {k for k in INDEX if INDEX[k] in domains} != set(items):
        raise ValueError
    return doc["rasengan"], items


def compare(first, second):
    old_adapter, old = read(first)
    new_adapter, new = read(second)
    if old_adapter != new_adapter or old.keys() != new.keys():
        raise ValueError
    result = {}
    for key in INDEX:
        if key not in old:
            continue
        row = result.setdefault(INDEX[key], {"total": 0, "before": 0, "after": 0, "gained": [], "lost": []})
        row["total"] += 1
        row["before"] += int(old[key])
        row["after"] += int(new[key])
        if old[key] != new[key]:
            row["gained" if new[key] else "lost"].append(key)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(compare(args.first, args.second), indent=2))
    except (OSError, KeyError, TypeError, RecursionError, ValueError):
        print("Use two complete run or score reports with matching tasks, version and adapter settings.", file=sys.stderr)
        sys.exit(2)
