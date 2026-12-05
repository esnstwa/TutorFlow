"""Run PZ02 checks and five individual functional seeds in a Git archive."""
import argparse
import hashlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile

BASE = "b565cae71c72680495849a072376f522a1f9e653"
TESTS = "c92028704005ebf29aefa8b972781a812dd27eeb"
FIX = "8c60b666848cf5cd723796de707f4ddf1d9d6bb3"
TEST = "tests/test_schedule_pz02.py"
SERVICE = "app/services.py"
ROUTER = "app/web/router.py"
SEEDS = (
    ("M1", SERVICE, 'payload.get("status", "scheduled")', 'payload.get("status", "completed_paid")'),
    ("M2", ROUTER, "end_at = start_at + duration", "end_at = start_at + duration + duration / 12"),
    ("M3", SERVICE, 'topic=str(payload["topic"]).strip()', 'topic=str(payload["topic"]).strip().upper()'),
    ("M4", SERVICE, 'topic=str(payload["topic"]).strip()', 'topic=str(payload["topic"])'),
    ("M5", ROUTER,
     'return JSONResponse({"ok": False, "error": "Занятие не найдено"}, status_code=404)\n    db.delete(item)',
     'return JSONResponse({"ok": False, "error": "Занятие не найдено"}, status_code=404)'),
)
FOLLOWUP = """

def test_mills_followup_trims_surrounding_spaces(schedule_case):
    body = lesson_payload(schedule_case["active_student_id"])
    body["topic"] = "  Алгебра  "
    response = schedule_case["client"].post("/api/lessons", json=body)
    assert response.status_code == 200, response.text
    assert response.json()["lesson"]["topic"] == "Алгебра"
"""


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args])


def run(root, out, label, test=TEST):
    xml = out / f"{label}.xml"
    command = [sys.executable, "-m", "pytest", test, "-q", "--tb=line", "-r", "f", f"--junitxml={xml}"]
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1",
           "DATABASE_URL": "sqlite+pysqlite:///:memory:", "PYTEST_ADDOPTS": ""}
    env.pop("PYTHONPATH", None)
    process = subprocess.run(command, cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    (out / f"{label}.txt").write_bytes(process.stdout)
    if process.returncode not in (0, 1) or not xml.exists():
        raise RuntimeError(f"{label}: pytest failed to start, exit={process.returncode}")
    suite = ET.parse(xml)
    errors = suite.findall(".//error")
    if errors:
        raise RuntimeError(f"{label}: fixture or collection errors, see log")
    cases = suite.findall(".//testcase")
    failures = {case.attrib["name"] for case in cases if case.find("failure") is not None}
    print(f"{label} | exit={process.returncode} | collected={len(cases)} | "
          f"fail={len(failures)} | {', '.join(sorted(failures))}", flush=True)
    return failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--clean-baseline", action="store_true", help="Run the same seeds on the historical corrected commit")
    args = parser.parse_args()
    product = FIX if args.clean_baseline else BASE
    seeds = SEEDS
    if args.clean_baseline:
        seeds = (
            SEEDS[0], SEEDS[1],
            ("M3", SERVICE, "topic=topic,", "topic=topic.upper(),"),
            ("M4", SERVICE, "topic=topic,", 'topic=str(payload["topic"]),'),
            SEEDS[4],
        )
    out = args.evidence.resolve()
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="tutorflow-pz04-mills-") as directory:
        root = Path(directory)
        with zipfile.ZipFile(io.BytesIO(git(args.repo, "archive", "--format=zip", product))) as archive:
            archive.extractall(root)
        frozen = git(args.repo, "show", f"{TESTS}:{TEST}")
        (root / TEST).write_bytes(frozen)
        print(f"Product={product}\nChecks={TESTS}\nCheck file SHA-256={hashlib.sha256(frozen).hexdigest()}", flush=True)
        for file in (SERVICE, ROUTER):
            print(f"{file} SHA-256={hashlib.sha256((root / file).read_bytes()).hexdigest()}", flush=True)
        origins = run(root, out, "00-frozen-baseline")
        if args.clean_baseline and origins:
            raise RuntimeError("The corrected baseline must pass before seeding")
        outcomes = {}
        for seed, name, before, after in seeds:
            path = root / name
            original = path.read_bytes()
            source = original.decode("utf-8").replace("\r\n", "\n")
            if source.count(before) != 1:
                raise RuntimeError(f"{seed}: expected exactly one matching line")
            changed = source.replace(before, after, 1)
            compile(changed, name, "exec")
            try:
                path.write_bytes(changed.encode("utf-8"))
                outcomes[seed] = run(root, out, seed) - origins
            finally:
                path.write_bytes(original)
            if (root / TEST).read_bytes() != frozen:
                raise RuntimeError("Frozen checks changed")
            print(f"{seed} additional detections = {sorted(outcomes[seed])}", flush=True)

        restored = run(root, out, "06-restored")
        if restored != origins:
            raise RuntimeError("Restored run differs from frozen baseline")
        for seed, name, before, after in seeds:
            if outcomes[seed] or seed != "M4":
                continue
            path = root / name
            original = path.read_bytes()
            (root / TEST).write_bytes(frozen + FOLLOWUP.encode("utf-8"))
            probe = TEST + "::test_mills_followup_trims_surrounding_spaces"
            try:
                if run(root, out, "07-followup-control", probe):
                    raise RuntimeError("Unseeded follow-up must pass")
                path.write_bytes(original.decode("utf-8").replace("\r\n", "\n").replace(before, after, 1).encode("utf-8"))
                if not run(root, out, "08-followup-M4", probe):
                    raise RuntimeError("M4 must fail the follow-up")
            finally:
                path.write_bytes(original)
                (root / TEST).write_bytes(frozen)
        if not args.clean_baseline:
            (root / SERVICE).write_bytes(git(args.repo, "show", f"{FIX}:{SERVICE}"))
            if run(root, out, "09-historical-fix-confirmation"):
                raise RuntimeError("Historical correction did not restore the test suite")
        missed = [seed for seed, failures in outcomes.items() if not failures]
        print(f"M={len(seeds)} m={len(seeds) - len(missed)} missed={missed}", flush=True)


if __name__ == "__main__":
    main()
