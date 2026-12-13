"""R5–R6 on the isolated PostgreSQL → Redis → Celery → gVisor path."""
import argparse
import json
import subprocess
from collections import Counter
from math import ceil
from pathlib import Path
from time import perf_counter_ns, sleep, time_ns

from calendar_io import LAB_DB, LAB_URL
from execution import PROTOCOL, freeze, write
from runner_io import examples
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

import app.students.models  # noqa: F401 - register related models
from app.models import Homework, HomeworkRecipient, HomeworkSubmission, Student, User
from app.programming.models import Attempt, TestCase, TestSuite
from app.programming.schemas import AttemptInput
from app.programming.service import IN_PROGRESS, new_attempt

REVIEW = LAB_DB != "pz04_lab"
BROKER_DB = 2 if LAB_DB == "pz04_lab_confirm" else int(REVIEW)
WORKER = "tf-pz4-" + LAB_DB.removeprefix("pz04_lab_") + "-worker" if REVIEW else "tf-pz4-worker"
BROKER_OPTIONS = (
    "-e", f"PROGRAMMING_REDIS_URL=redis://redis:6379/{BROKER_DB}",
    "-e", f"DATABASE_URL=postgresql+psycopg://postgres@db/{LAB_DB}",
)
NETWORK = "tf-pz4-lab"
IMAGE = "tf-pz4-app:local"
ORDER = ((1, 2), (2, 1), (1, 2), (2, 1), (1, 2), (2, 1), (1, 2))


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True, encoding="utf-8").strip()


def ensure_worker(number):
    name = f"{WORKER}-{number}"
    state = subprocess.run(["docker", "inspect", "-f", "{{.State.Status}}", name],
                           capture_output=True, text=True, check=False)
    if state.returncode:
        docker("run", "-d", "--name", name, "--hostname", name, "--network", NETWORK,
               "--user", "65534:65534", *BROKER_OPTIONS, IMAGE, "celery", "-A",
               "app.programming.queue", "worker", "--concurrency=2", "--loglevel=WARNING", "-E")
    elif state.stdout.strip() != "running":
        docker("start", name)
    else:
        return
    for _ in range(10):
        probe = subprocess.run(["docker", "exec", name, "celery", "-A", "app.programming.queue",
                                "inspect", "ping", "-d", f"celery@{name}", "--timeout=2"],
                               capture_output=True, check=False)
        if probe.returncode == 0:
            return
        sleep(1)
    raise RuntimeError(f"No response from {name}")


def seed(factory, cases):
    with factory.begin() as db:
        assert db.scalar(text("select current_database()")) == LAB_DB
        assert not db.scalar(select(User.id).where(User.email == "pz4-study-teacher@example.test"))
        teacher = User(email="pz4-study-teacher@example.test", first_name="Учитель",
                       role="teacher", password_hash="fixture")
        db.add(teacher)
        db.flush()
        homework = Homework(teacher_id=teacher.id, title="Сумма", kind="programming")
        db.add(homework)
        db.flush()
        db.add(TestSuite(homework_id=homework.id, version=1, language="python",
                         description="Сумма двух чисел", input_format="Два числа",
                         output_format="Одно число", constraints="Целые числа",
                         tests=[TestCase(**case) for case in cases]))
        ids = []
        for i in range(24):
            student = Student(teacher_id=teacher.id, first_name=f"Ученик {i}", grade="8", subject="Python")
            db.add(student)
            db.flush()
            recipient = HomeworkRecipient(homework_id=homework.id, student_id=student.id)
            db.add(recipient)
            db.flush()
            ids.append(recipient.id)
        return ids


def clocks(factory):
    with factory() as db:
        start = time_ns()
        stamp = db.scalar(text("select clock_timestamp()"))
        stop = time_ns()
    low, high = (start/1e9, stop/1e9)
    remote = stamp.timestamp()
    return {"local_start": low, "remote": remote, "local_end": high,
                "offset_min": remote-high, "offset_max": remote-low}


def attempts(factory, ids):
    with factory() as db:
        return db.scalars(select(Attempt).where(Attempt.id.in_(ids))).all()


def run_batch(factory, recipients, payloads, expected):
    began = perf_counter_ns()
    deadline = began+120_000_000_000
    ids, timing = [], {}
    for index, (recipient, data) in enumerate(zip(recipients, payloads, strict=True)):
        target = began+index*100_000_000
        sleep(max(0, target-perf_counter_ns())/1e9)
        started = perf_counter_ns()
        with factory() as db:
            attempt = new_attempt(db, db.get(HomeworkRecipient, recipient), data)
            attempt_id = attempt.id
        ids.append(attempt_id)
        timing[attempt_id] = {"recipient": recipient, "ordinal": index,
                                  "planned_offset_ns": target-began, "sent_offset_ns": started-began,
                                  "committed_offset_ns": perf_counter_ns()-began}
    with factory() as db:
        observed, pending = {}, set(ids)
        while pending and perf_counter_ns() < deadline:
            states = db.execute(select(Attempt.id, Attempt.status, Attempt.runs).where(Attempt.id.in_(pending))).all()
            stamp = perf_counter_ns()
            for attempt_id, status, runs in states:
                if status not in IN_PROGRESS:
                    observed[attempt_id] = stamp
                    pending.remove(attempt_id)
            db.rollback()
            if pending:
                sleep(.04)
    end = max(observed.values()) if not pending else perf_counter_ns()
    rendered = {}
    with factory() as db:
        for attempt in db.scalars(select(Attempt).where(Attempt.id.in_(ids))):
            timing_data = timing[attempt.id]
            index = timing_data["ordinal"]
            cases = [(row["status"], row["stdout"]) for row in attempt.results or []]
            latency = (attempt.finished_at-attempt.created_at).total_seconds() if attempt.finished_at else None
            wanted = expected[index]
            rendered[attempt.id] = dict(**timing_data, status=attempt.status, score=attempt.score,
                cases=cases, latency_s=latency, created=attempt.created_at.isoformat(),
                finished=attempt.finished_at.isoformat() if attempt.finished_at else None,
                observed_offset_ns=observed[attempt.id]-began if attempt.id in observed else None,
                submission_id=attempt.submission_id, runs=attempt.runs,
                gateway_ms=[row["elapsed_ms"] for row in attempt.results or []],
                equivalent=(attempt.status, attempt.score, cases) == wanted)
        measured = db.execute(select(HomeworkSubmission.homework_recipient_id, HomeworkSubmission.id)
                              .where(HomeworkSubmission.id.in_([r["submission_id"] for r in rendered.values()]))).all()
        counts = Counter(recipient for recipient, _ in measured)
    valid = [item["latency_s"] for item in rendered.values() if item["equivalent"]]
    return {"wall_ns": end-began, "complete": not pending, "correct": len(valid), "attempts": rendered,
                "one_submission_per_recipient": set(counts) == set(recipients) and set(counts.values()) == {1},
                "p95_s": sorted(valid)[ceil(.95*len(valid))-1] if valid else None}


def observe_dispatch():
    # Keep the application dispatcher unchanged. Record the Redis send immediately
    # after the actual command, with the same dispatch and polling implementation.
    from app.core.database import SessionLocal
    from app.programming.queue import dispatch_one, publish_attempt

    def send(attempt_id):
        started = time_ns()
        publish_attempt(attempt_id)
        print(json.dumps({"stage": "published", "id": attempt_id,
                              "start_ns": started, "end_ns": time_ns()}), flush=True)

    while True:
        with SessionLocal() as db:
            if dispatch_one(db, send):
                continue
        sleep(2)


def observe_events():
    from app.programming.queue import celery

    def emit(event):
        selected = {key: event[key] for key in ("type", "uuid", "timestamp", "local_received", "pid")
                    if key in event}
        print(json.dumps(selected), flush=True)

    with celery.connection() as conn:
        receiver = celery.events.Receiver(conn, handlers={"*": emit})
        print(json.dumps({"stage": "event_receiver_ready"}), flush=True)
        receiver.capture(limit=None, timeout=None, wakeup=False)


def duplicate_delivery(factory, out, batch):
    attempt_id = max(batch["attempts"], key=lambda key: batch["attempts"][key]["ordinal"])
    def read_state():
        with factory() as db:
            attempt = db.get(Attempt, attempt_id)
            records = db.scalars(select(HomeworkSubmission.id).where(
                HomeworkSubmission.homework_recipient_id == attempt.recipient_id
            ).order_by(HomeworkSubmission.id)).all()
            return {"runs": attempt.runs, "score": attempt.score, "results": attempt.results,
                        "submission_id": attempt.submission_id, "submissions": records,
                        "finished": attempt.finished_at.isoformat()}
    def finished_events():
        lines = docker("logs", "tf-pz4-events").splitlines()
        return sum(attempt_id in line and '"task-succeeded"' in line for line in lines)

    before, events_before = read_state(), finished_events()
    docker("exec", "tf-pz4-dispatch", "python", "-c",
           "from app.programming.queue import publish_attempt; import sys; publish_attempt(sys.argv[1])",
           attempt_id)
    for _ in range(25):
        sleep(.2)
        if finished_events() > events_before:
            break
    after = read_state()
    delivered = finished_events() > events_before
    write(out / "celery-duplicate.json", {"id": attempt_id, "delivered": delivered,
          "unchanged": before == after, "before": before, "after": after})
    assert delivered and before == after, "Duplicate delivery was not confirmed idempotent"


def candidate(out):
    solutions, cases, _ = examples()
    from app.programming.grading import normalize_output
    replay = json.loads((out / "replay.json").read_text(encoding="utf-8"))
    by_solution = []
    for _, outputs in replay["variants"]:
        tests = [("accepted" if normalize_output(row["stdout"]) == normalize_output(case["expected"])
                  else "wrong_answer", row["stdout"]) for case, row in zip(cases, outputs, strict=True)]
        passed = sum(status == "accepted" for status, _ in tests)
        by_solution.append(("accepted" if passed == 3 else "wrong_answer", passed*100//3, tests))
    expected = [by_solution[index%2] for index in range(24)]
    engine = create_engine(LAB_URL)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    recipients = seed(factory, cases)
    checksum = freeze(out / "celery-input.json", {"solutions": solutions, "cases": cases,
                      "recipients": recipients, "order": [index%2 for index in range(24)],
                      "arrival_interval_ms": 100, "replicas": ORDER})
    data = [AttemptInput(version=1, mode="full", source=solutions[i%2]) for i in range(24)]
    rows = []
    if REVIEW:
        from warmup import observe, review_blocks

        schedule = observe(review_blocks((1, 2), infrastructure=True))
    else:
        schedule = ((block, replicas, block < 2, None)
                    for block, pair in enumerate(ORDER) for replicas in pair)
    for block, replicas, warming, record in schedule:
        ensure_worker(1)
        if replicas == 2:
            ensure_worker(2)
        else:
            status = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}}", f"{WORKER}-2"],
                                    capture_output=True, text=True, check=False)
            if status.stdout.strip() == "true":
                docker("stop", f"{WORKER}-2")
        if block == 0:
            resources = {}
            for number in range(1, replicas + 1):
                name = f"{WORKER}-{number}"
                resources[name] = docker("exec", name, "sh", "-c",
                    "grep Cpus_allowed_list /proc/self/status; cat /sys/fs/cgroup/cpu.max; "
                    "cat /sys/fs/cgroup/memory.max; celery --version")
            write(out / f"worker-{replicas}-resources.json", resources)
        before = clocks(factory)
        row = run_batch(factory, recipients, data, expected)
        rows.append(dict(block=block, warmup=warming, replicas=replicas,
                         clock_before=before, clock_after=clocks(factory), **row))
        write(out / "celery.json", {"protocol": PROTOCOL, "source_sha256": checksum, "infrastructure_warmup": REVIEW, "rows": rows})
        print("celery", block, replicas, round(row["wall_ns"]/1e9, 3), row["correct"], row["p95_s"],
              flush=True)
        if not row["complete"]:
            raise RuntimeError("Series did not drain before the deadline")
        if record:
            record(row["wall_ns"])
    if not REVIEW:
        duplicate_delivery(factory, out, rows[-1])
    engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("series", choices=("run", "dispatch", "events"))
    parser.add_argument("out", type=Path, nargs="?")
    args = parser.parse_args()
    if args.series == "run":
        candidate(args.out)
    elif args.series == "dispatch":
        observe_dispatch()
    else:
        observe_events()
