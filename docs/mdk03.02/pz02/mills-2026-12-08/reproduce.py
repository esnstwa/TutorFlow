"""Repeat the frozen PZ02 lesson-creation experiment in isolated Git exports."""
import argparse
import difflib
import hashlib
import io
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape
import zipfile

BASE = "431e2d031080e54eb69b7edcf4b26392e87d763f"
FROZEN = "abbebe954e28e546b42d99068b8b18379c177309"
TEST = "tests/test_schedule_mills_pz02.py"
FIXTURE = "tests/test_schedule_pz02.py"
PRODUCT = "app/services.py"
SEEDS = (
    ("M1", 'value = value.strip() if field != "teacher_note" else value',
     'value = value.strip() if field not in ("teacher_note", "subject") else value'),
    ("M2", 'if required and not value:',
     'if required and not value and field != "subject":'),
    ("M3", 'status = payload.get("status", item.status if item else "scheduled")',
     'status = payload.get("status", item.status if item else "completed_paid")'),
    ("M4", 'location = text("location", item.location if item else "", 300)',
     'location = text("location", item.location if item else "Онлайн", 300)'),
    ("M5", 'status = payload.get("status", item.status if item else "scheduled")',
     'status = payload.get("status", item.status if item else "scheduled")\n'
     '    if item is None and status == "cancelled":\n        status = "scheduled"'),
)
FOLLOWUP = "tests/test_schedule_mills_followup.py"


def git(root, *args):
    return subprocess.check_output(["git", "-c", "core.autocrlf=false", "-C", str(root), *args])


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write_log(path, value):
    path.write_text(value, encoding="utf-8", newline="\n")


def redact(text, locations):
    for path, replacement in locations:
        text = text.replace(str(path), replacement).replace(path.as_posix(), replacement)
    return text.replace(Path(sys.executable).parents[1].name, "<venv-dir>")


def run(root, out, label, expected_count, locations, test=TEST):
    xml = out / f"{label}.xml"
    args = [sys.executable, "-m", "pytest", test, "-vv", "--tb=short", f"--junitxml={xml}"]
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1",
           "DATABASE_URL": "sqlite+pysqlite:///:memory:", "PYTEST_ADDOPTS": ""}
    env.pop("PYTHONPATH", None)
    process = subprocess.run(args, cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    write_log(out / f"{label}.txt", redact(process.stdout.decode("utf-8", errors="replace"), locations))
    if not xml.is_file():
        raise RuntimeError(f"{label}: no JUnit report (exit {process.returncode})")
    raw = xml.read_text(encoding="utf-8")
    report = ET.fromstring(raw)
    xml_locations = [(path, escape(label)) for path, label in locations]
    public_xml = redact(raw, xml_locations).replace("<venv-dir>", "&lt;venv-dir&gt;")
    ET.fromstring(public_xml)
    write_log(xml, public_xml)
    cases = report.findall(".//testcase")
    if len(cases) != expected_count or report.findall(".//error") or report.findall(".//skipped"):
        raise RuntimeError(f"{label}: wrong test count, infrastructure error or skip")
    failures = [case.attrib["name"] for case in cases if case.find("failure") is not None]
    if process.returncode != bool(failures):
        raise RuntimeError(f"{label}: discrepant pytest exit {process.returncode}")
    return failures


def patch_bytes(original, before, after):
    source = original.decode("utf-8")
    if source.count(before) != 1:
        raise RuntimeError("The mutation must match exactly one source fragment")
    changed = source.replace(before, after, 1)
    compile(changed, PRODUCT, "exec")
    return "".join(difflib.unified_diff(
        source.splitlines(keepends=True), changed.splitlines(keepends=True),
        fromfile=f"a/{PRODUCT}", tofile=f"b/{PRODUCT}",
    )).encode("utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    repo = args.repo.resolve()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    evidence = out / "evidence"
    patches = out / "patches"
    evidence.mkdir()
    patches.mkdir()
    source = git(repo, "archive", "--format=zip", BASE)
    frozen = git(repo, "show", f"{FROZEN}:{TEST}")
    fixture = git(repo, "show", f"{BASE}:{FIXTURE}")
    followup = Path(__file__).with_name("followup.py").read_bytes()
    summary = [
        f"Platform={platform.platform()} | Python={platform.python_version()}",
        f"Product={BASE}", f"Frozen={FROZEN}",
        f"{TEST} SHA-256={sha(frozen)}", f"{FIXTURE} SHA-256={sha(fixture)}",
    ]

    with tempfile.TemporaryDirectory(prefix="tutorflow-mills-") as directory:
        root = Path(directory)
        with zipfile.ZipFile(io.BytesIO(source)) as archive:
            archive.extractall(root)
        git(root, "init", "-q", "--initial-branch=experiment")
        (root / TEST).write_bytes(frozen)
        (root / FIXTURE).write_bytes(fixture)
        original = git(repo, "show", f"{BASE}:{PRODUCT}")
        (root / PRODUCT).write_bytes(original)
        summary.append(f"{PRODUCT} SHA-256={sha(original)}")
        locations = [(root, "<experiment>"), (out, "<out>"),
                     (Path(sys.executable).parents[1], "<venv>"), (Path.home(), "<user-home>")]

        def record(label, count=9, test=TEST):
            if (root / TEST).read_bytes() != frozen or (root / FIXTURE).read_bytes() != fixture:
                raise RuntimeError("Frozen test or its fixture changed")
            failures = run(root, evidence, label, count, locations, test)
            line = f"{label} | {count - len(failures)} PASS | {len(failures)} FAIL"
            if failures:
                line += " | " + ", ".join(failures)
            summary.append(line)
            print(line, flush=True)
            return failures

        if record("02-frozen-baseline"):
            raise RuntimeError("The product must pass the frozen suite before seeding")
        detected = []
        missed = []
        for seed, before, after in SEEDS:
            patch = patches / f"{seed}.patch"
            patch.write_bytes(patch_bytes(original, before, after))
            git(root, "apply", "--check", str(patch))
            git(root, "apply", str(patch))
            try:
                (detected if record(seed) else missed).append(seed)
            finally:
                git(root, "apply", "--reverse", str(patch))
                if (root / PRODUCT).read_bytes() != original:
                    raise RuntimeError(f"{seed}: source restoration does not match the baseline")
            summary.append(f"{seed} patch SHA-256={sha(patch.read_bytes())} | restored={sha(original)}")
        if record("03-restored"):
            raise RuntimeError("Restored product failed the frozen suite")
        if "M5" in missed:
            (root / FOLLOWUP).write_bytes(followup)
            if record("04-followup-control", 1, FOLLOWUP):
                raise RuntimeError("Clean follow-up must pass")
            patch = patches / "M5.patch"
            git(root, "apply", str(patch))
            try:
                if not record("05-followup-M5", 1, FOLLOWUP):
                    raise RuntimeError("The follow-up did not detect M5")
            finally:
                git(root, "apply", "--reverse", str(patch))
            (root / FOLLOWUP).unlink()
        if (root / PRODUCT).read_bytes() != original:
            raise RuntimeError("The source was not restored")
    summary.append(f"M={len(SEEDS)} m={len(detected)} missed={','.join(missed)}")
    write_log(evidence / "summary.txt", "\n".join(summary) + "\n")
    print(summary[-1], flush=True)


if __name__ == "__main__":
    main()
