"""Reproducible CPU and shared-state experiments for both TutorFlow modules."""
import argparse
import hashlib
import json
import multiprocessing as mp
import os
import pickle
import platform
import random
import subprocess
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from threading import Barrier, Lock
from time import perf_counter_ns, process_time_ns, sleep, time_ns

from app.programming.grading import RunResult, grade
from app.programming.models import TestCase
from app.schedule.calendar import (
    MOSCOW,
    CalendarEventService,
    CalendarLesson,
    CalendarSubmission,
    InMemoryCalendarEventSource,
)

SEED = 10404
MODES = (0, 1, 2, 4, 8, 12)
PROTOCOL = "f4b7a02d74333e2e8095a13a2bfe89a50db1f89e"


def digest(value):
    return hashlib.sha256(pickle.dumps(value, protocol=5)).hexdigest()


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def freeze(path, value):
    subprocess.run(["git", "merge-base", "--is-ancestor", PROTOCOL, "HEAD"], check=True)
    write(path, value)
    checksum = hashlib.sha256(path.read_bytes()).hexdigest()
    path.with_suffix(".sha256").write_text(f"{checksum}  {path.name}\n", encoding="ascii")
    return checksum


def blocks(modes):
    for index in range(7):
        offset = index % len(modes)
        for mode in modes[offset:] + modes[:offset]:
            yield index, mode


def calendar_inputs():
    base = datetime(2027, 1, 1, tzinfo=MOSCOW)
    rng = random.Random(SEED)
    values = []
    for index in range(131072):
        stamp = base + timedelta(hours=index)
        if index % 4:
            status = rng.choice(("scheduled", "completed", "cancelled"))
            values.append(CalendarLesson(1, index, stamp, stamp + timedelta(hours=1),
                                         status, {"id": index, "status": status}))
        else:
            values.append(CalendarSubmission(1, index, "SUBMITTED", stamp))
    return values


def calendar_kernel(rows):
    lessons = [row for row in rows if isinstance(row, CalendarLesson)]
    submissions = [row for row in rows if isinstance(row, CalendarSubmission)]
    service = CalendarEventService(InMemoryCalendarEventSource(lessons=lessons, submissions=submissions))
    events = service.list_events(teacher_id=1)
    return events[:len(lessons)], events[len(lessons):]


class Replay:
    def __init__(self, outcomes):
        self.outcomes = outcomes

    def run(self, source, stdin):
        return self.outcomes[source, stdin]


def grading_kernel(rows):
    variants, cases, first, last = rows
    tests = [TestCase(**case) for case in cases]
    solutions = [source for source, _ in variants]
    runner = Replay({(source, case["stdin"]): RunResult.model_validate(output)
                     for source, outputs in variants for case, output in zip(cases, outputs, strict=True)})
    return [(index, grade(runner, solutions[index % len(solutions)], tests)) for index in range(first, last)]


def ranges(size, workers):
    return [(size * index // workers, size * (index + 1) // workers) for index in range(workers)]


def execute(kernel, rows):
    start, cpu = perf_counter_ns(), process_time_ns()
    result = kernel(rows)
    return result, {"pid": os.getpid(), "start_ns": start, "end_ns": perf_counter_ns(),
                        "cpu_ns": process_time_ns() - cpu}


def barrier_start(barrier):
    barrier.wait(timeout=45)


def sequential(kernel, job):
    return [execute(kernel, job)]


def parallel(kernel, jobs, workers):
    ctx = mp.get_context("spawn")
    start = perf_counter_ns()
    sync = ctx.Barrier(workers)
    with ProcessPoolExecutor(workers, mp_context=ctx, initializer=barrier_start, initargs=(sync,)) as pool:
        futures = [pool.submit(execute, kernel, job) for job in jobs]
        submitted = perf_counter_ns()
        rows = [future.result() for future in futures]
        received = perf_counter_ns()
    return rows, {"submit_ns": submitted-start, "compute_and_transfer_ns": received-submitted,
                      "shutdown_ns": perf_counter_ns()-received}


def merge(parts, module):
    if module == "calendar":
        return [event for stage in (0, 1) for part in parts for event in part[stage]]
    return [row for part in parts for row in part]


def cpu_series(out, module, replay=None, modes=MODES, review=False, minimum_drop=0.0):
    if module == "calendar":
        data = calendar_inputs()
        identity = [{"type": type(row).__name__, "id": index, "stamp": (row.start_at if
                     isinstance(row, CalendarLesson) else row.submitted_at).isoformat(),
                     "status": row.status} for index, row in enumerate(data)]
        size, kernel = len(data), calendar_kernel
        job = lambda left, right: data[left:right]
    else:
        identity = json.loads(replay.read_text(encoding="utf-8"))
        size, kernel = 65536, grading_kernel
        job = lambda left, right: (identity["variants"], identity["cases"], left, right)
        identity["copies"] = size
    checksum = freeze(out / f"{module}-cpu-input.json", identity)
    reference = merge([kernel(job(0, size))], module)
    expected_hash = digest(reference)
    series = []
    if review:
        from warmup import observe, review_blocks

        schedule = observe(review_blocks(modes, minimum_drop=minimum_drop))
    else:
        schedule = ((block, p, block < 2, None) for block, p in blocks(modes))
    for block, p, warming, record in schedule:
        t = perf_counter_ns()
        jobs = [job(left, right) for left, right in ranges(size, p or 1)]
        ready = perf_counter_ns()
        rows, stages = parallel(kernel, jobs, p) if p else (sequential(kernel, jobs[0]), {})
        received = perf_counter_ns()
        result = merge([part for part, _ in rows], module)
        end = perf_counter_ns()
        assert result == reference
        series.append(dict(block=block, warmup=warming, p=p, wall_ns=end-t, sampled_at_ns=time_ns(), build_ns=ready-t,
                           merge_ns=end-received, processes=[details for _, details in rows], **stages))
        write(out / f"{module}-cpu.json", {"protocol": PROTOCOL, "source_sha256": checksum,
              "result_sha256": expected_hash, "input_size": size, "python": platform.python_version(),
              "cpu_count": os.cpu_count(), "minimum_warmup_drop": minimum_drop, "rows": series})
        print(module, "CPU", block, p, round((end-t)/1e6, 2), "warmup" if warming else "sample", flush=True)
        if record:
            record(end-t)


def state_run(rows, module, mode, widen):
    start = Barrier(2)
    lock = Lock()
    shared = Counter() if module == "calendar" else {}
    locals_ = [Counter() if module == "calendar" else {} for _ in range(2)]

    def update(state, key, index):
        old = state.get(key, 0)
        if widen and index % 32 == 0:
            sleep(0.0001)
        state[key] = old + 1 if module == "calendar" else 1
        return old == 0

    def worker(slot):
        state = locals_[slot] if mode == "merge" else shared
        accepted = Counter()
        start.wait()
        for index, key in enumerate(rows[slot::2]):
            if mode == "lock":
                with lock:
                    first_seen = update(state, key, index)
            else:
                first_seen = update(state, key, index)
            if module == "grading" and first_seen:
                accepted[key] += 1
        return accepted

    t = perf_counter_ns()
    with ThreadPoolExecutor(2) as pool:
        first, second = pool.map(worker, range(2))
    if module == "grading":
        # Local delivery logs are merged by key before applying final side effects.
        result = Counter(dict.fromkeys(first.keys() | second.keys(), 1)) if mode == "merge" else first + second
    elif mode == "merge":
        result = locals_[0] + locals_[1]
    else:
        result = shared
    return result, perf_counter_ns() - t


def race_series(out, module):
    rng = random.Random(SEED)
    if module == "calendar":
        data = [((index % 16, ("lesson", "review")[(index // 16) % 2]), index)
                for index in range(4096)]
        rng.shuffle(data)
        # Both bucket aggregates and ID multiplicities are independently observed.
        keys = [key for group, index in data for key in (("group", *group), ("id", index))]
        correct = Counter(keys)
    else:
        unique = [(index // 4, index % 4) for index in range(4096)]
        # Place re-deliveries on the opposite thread, retaining a seeded dispatch order.
        rng.shuffle(unique)
        delivery = unique[:1024]
        keys = [key for pair in zip(delivery, delivery, strict=True) for key in pair] + unique[1024:]
        correct = Counter(dict.fromkeys(unique, 1))
    # Preserve contention in the calendar: group+ID records are placed on alternating workers.
    if module == "calendar":
        keys = [key for index in range(0, len(keys), 4) for key in
                (keys[index], keys[index + 2], keys[index + 1], keys[index + 3])]
    checksum = freeze(out / f"{module}-race-input.json", keys)
    rows = []
    for index in range(100):
        for mode in ("unsafe", "lock", "merge"):
            result, elapsed = state_run(keys, module, mode, widen=True)
            rows.append({"mode": mode, "index": index, "widened": True, "equivalent": result == correct,
                             "mismatches": sum(value != result[key] for key, value in correct.items()),
                             "elapsed_ns": elapsed})
    for block, mode in blocks(("lock", "merge")):
        result, elapsed = state_run(keys, module, mode, widen=False)
        assert result == correct
        rows.append({"mode": mode, "index": block, "warmup": block<2, "widened": False,
                         "equivalent": True, "mismatches": 0, "elapsed_ns": elapsed})
    write(out / f"{module}-race.json", {"protocol": PROTOCOL, "source_sha256": checksum,
          "key_count": len(correct), "control_sha256": digest(correct), "rows": rows})
    print(module, "RACE", {mode: sum(not row["equivalent"] for row in rows if row["mode"] == mode)
                            for mode in ("unsafe", "lock", "merge")}, flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("series", choices=("cpu", "race"))
    parser.add_argument("module", choices=("calendar", "grading"))
    parser.add_argument("out", type=Path)
    parser.add_argument("--replay", type=Path)
    parser.add_argument("--processes", type=int, nargs="+", default=MODES)
    parser.add_argument("--review-warmup", action="store_true")
    parser.add_argument("--minimum-warmup-drop", type=float, choices=(0.0, 0.05), default=0.0)
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    if args.series == "cpu":
        cpu_series(args.out, args.module, args.replay, tuple(args.processes), args.review_warmup,
                   args.minimum_warmup_drop)
    else:
        race_series(args.out, args.module)


if __name__ == "__main__":
    main()
