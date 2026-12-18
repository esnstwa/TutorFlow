"""Repeat only the cost measurement, leaving the race-frequency observations intact."""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from execution import PROTOCOL, state_run, write
from warmup import observe, review_blocks


def repeat(original, output, module):
    label = f"{module}-race-input"
    source = original / f"{label}.json"
    checksum = hashlib.sha256(source.read_bytes()).hexdigest()
    assert checksum == (original / f"{label}.sha256").read_text().split()[0]
    keys = [tuple(row) for row in json.loads(source.read_text(encoding="utf-8"))]
    expected = Counter(keys) if module == "calendar" else Counter(dict.fromkeys(keys, 1))
    rows = []
    for block, mode, warming, record in observe(review_blocks(("lock", "merge"))):
        result, spent = state_run(keys, module, mode, widen=False)
        assert result == expected
        rows.append({"mode": mode, "index": block, "warmup": warming,
                     "widened": False, "equivalent": True, "mismatches": 0, "elapsed_ns": spent})
        write(output / f"{module}-cost.json", {"protocol": PROTOCOL, "source_sha256": checksum, "rows": rows})
        record(spent)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("original", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    for module in ("calendar", "grading"):
        repeat(args.original, args.output, module)
