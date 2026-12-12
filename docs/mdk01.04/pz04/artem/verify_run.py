"""Check completeness and integrity of the evidence independently of the report."""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from execution import PROTOCOL

SERIES = {
    "calendar-cpu": ("p", (0,1,2,4,8,12), "calendar-cpu-input"),
    "grading-cpu": ("p", (0,1,2,4,8,12), "grading-cpu-input"),
    "calendar-io": ("mode", (1,2,4,8), "scaled-input"),
    "calendar-ab-pz02": ("mode", ("A","B"), "original-input"),
    "calendar-ab-postgres": ("mode", ("A","B"), "scaled-input"),
    "runner-io": ("k", (1,2,4,8), "runner-input"),
    "celery": ("replicas", (1,2), "celery-input"),
}


def read(out, key):
    return json.loads((out / f"{key}.json").read_text(encoding="utf-8-sig"))


def verify(out, figures=False):
    for manifest in sorted(out.glob("*.sha256")):
        expected, asset = manifest.read_text(encoding="ascii").strip().split("  ")
        with (out / asset).open("rb") as stream:
            assert hashlib.file_digest(stream, "sha256").hexdigest() == expected, asset
    for series, (field, modes, source) in SERIES.items():
        evidence = read(out, series)
        assert evidence["protocol"] == PROTOCOL, series
        assert evidence["source_sha256"] == (out / f"{source}.sha256").read_text().split()[0], series
        assert len(evidence["rows"]) == 7 * len(modes), series
        for warmup, n in ((True, 2), (False, 5)):
            counters = Counter(row[field] for row in evidence["rows"] if row["warmup"] == warmup)
            assert counters == Counter(dict.fromkeys(modes, n)), (series, counters)
        assert all(row["wall_ns"] > 0 for row in evidence["rows"]), series
        print(f"{series}: {len(evidence['rows'])} rows, input verified")
    for module in ("calendar", "grading"):
        series = f"{module}-race"
        evidence = read(out, series)
        assert evidence["protocol"] == PROTOCOL
        assert evidence["source_sha256"] == (out / f"{series}-input.sha256").read_text().split()[0]
        for mode in ("unsafe", "lock", "merge"):
            assert len([r for r in evidence["rows"] if r["widened"] and r["mode"] == mode]) == 100
        assert all(row["equivalent"] for row in evidence["rows"] if row["mode"] != "unsafe")
        print(f"{series}: three modes x 100 checks, both corrected modes preserve invariant")
    chain = read(out, "celery")
    assert all(len(row["attempts"]) == 24 for row in chain["rows"])
    assert read(out, "celery-duplicate")["unchanged"]
    if figures:
        from PIL import Image
        for number in range(1, 8):
            with Image.open(out / "screenshots" / f"{number:02d}.png") as image:
                assert image.width >= 1200 and image.height >= 700
                assert len(image.getcolors(maxcolors=65536) or []) != 1
        print("7 screenshots verified")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--figures", action="store_true")
    args = parser.parse_args()
    verify(args.out, args.figures)
