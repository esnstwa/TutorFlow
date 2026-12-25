"""Явный запуск Р4: диагностика гонки либо измерение двух корректных вариантов."""
import argparse
from dataclasses import dataclass
import hashlib
from importlib.metadata import distributions
import json
import math
import os
from pathlib import Path
import platform
import statistics
import sys
import time

from experiments import attachment_summary_r4 as model
from experiments.attachment_batch_r3 import isolated_path
from experiments.attachment_batch_r3_run import (
    CPU_MAX, POWER, RAM_MIN, ROOT, SPACE_MIN, WAIT_LIMIT, cpu_times, git, hard_violations, now, ps, resources,
)

BASE = "ca6cd21a202d1157764fa8aa98099fd2cadb6cd3"
EXPECTATIONS_COMMIT = "842893bacc04275ba2bde52383ac124fd55dd153"
EXPECTATIONS_PATH = "docs/mdk01.04/pz04/student/r4/EXPECTATIONS.md"
EXPECTATIONS_BLOB = "ad697a5c215f083e6d1d5c57a8fe80a8b92c72cf"
PROTOCOL = "r4-race-v1"
INPUT_DIGESTS = {
    "witness": "5cf0691a80d27e2d2231cc7e8f97c7eb4166bbdebb47c92a26fb0acb9dd26d2d",
    "stress": "40ae09a4e0ba13a670037117b78bdd72c7a9409ee8dce89f94825007b173b372",
    "benchmark": "4b177fa2afc65ba48dd71cd5f4aedde1581f79867aebc874f312918115b01a7e",
}
PRELIMINARY_WINDOW, OPERATION_WINDOW = 30, 5
WARM_MIN, WARM_MAX, MAIN_PAIRS, WARM_CHANGE = 2, 6, 10, 0.05


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii")


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


@dataclass(frozen=True)
class Fixture:
    blocks: tuple
    expected: model.Summary
    manifest: dict


def prepare_fixture(records, workers):
    blocks = model.partition(records, workers)
    manifest = dict(
        workers=workers, count=len(records),
        blocks=[dict(start_id=block[0].id, stop_id_exclusive=block[-1].id + 1) for block in blocks],
        records=[[row.id, row.mime_type, row.size_bytes] for row in records],
    )
    expected = model.reference(records)
    if model.totals(expected) != dict(count=len(records), size_bytes=sum(row.size_bytes for row in records)):
        raise ValueError("Reference totals do not match the input")
    return Fixture(blocks, expected, manifest)


def session_target(path):
    if Path.cwd().resolve() != ROOT.resolve():
        raise ValueError("Run from the checkout root to resolve the application's file storage configuration")
    target = isolated_path(path)
    root = ROOT.resolve()
    if target.is_relative_to(root) or root.is_relative_to(target):
        raise ValueError("Session directory and checkout must be disjoint")
    if target.exists() or not target.parent.is_dir():
        raise ValueError("The session directory must be new and have an existing parent")
    return target


def new_session(path):
    target = session_target(path)
    target.mkdir(exist_ok=False)
    return target


def write_json(path, value):
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def manifest_for(out):
    files = sorted(path for path in out.iterdir() if path.is_file())
    artifacts = {}
    for path in files:
        with path.open("rb") as stream:
            artifacts[path.name] = hashlib.file_digest(stream, "sha256").hexdigest()
    return artifacts


def journal(path, identity):
    def emit(event):
        with path.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps({**identity, "utc": now(), **event}, ensure_ascii=False) + "\n")
    return emit


def sample(seconds, volume):
    initial = resources(volume)
    if hard_violations(initial):
        return initial
    sample_started = time.monotonic()
    start = cpu_times()
    time.sleep(seconds)
    end = cpu_times()
    idle, total = end[0] - start[0], end[1] - start[1]
    if total <= 0 or not 0 <= idle <= total:
        raise RuntimeError("Invalid system CPU sampling interval")
    return dict(**resources(volume), initial_resources=initial, cpu_raw_start=start, cpu_raw_end=end,
                sample_elapsed_s=time.monotonic() - sample_started, cpu_percent=100 * (total - idle) / total)


def admission(probe, interval, emit, *, tag, clock=time.monotonic):
    started = clock()
    checks = 0
    while clock() - started + interval <= WAIT_LIMIT:
        checks += 1
        emit(dict(event="probe_started", tag=tag, check=checks, sample_seconds=interval))
        try:
            state = probe(interval)
            reasons = hard_violations(state) + hard_violations(state.get("initial_resources", state))
            cpu = state.get("cpu_percent")
            elapsed = clock() - started
            if reasons:
                status = "CONDITION_FAILED"
            elif elapsed > WAIT_LIMIT:
                status = "ADMISSION_TIMEOUT"
            elif type(cpu) not in (int, float) or not math.isfinite(cpu) or not 0 <= cpu <= 100:
                status = "PROBE_ERROR"
            else:
                status = "READY" if cpu <= CPU_MAX else "CPU_BUSY"
            result = dict(status=status, elapsed_s=elapsed, checks=checks, state=state,
                          reasons=list(dict.fromkeys(reasons)))
        except Exception as error:
            result = dict(status="PROBE_ERROR", elapsed_s=clock() - started, checks=checks,
                          error_type=type(error).__name__, error=str(error))
        emit(dict(event="probe_result", tag=tag, **result))
        if result["status"] != "CPU_BUSY":
            return result
    result = dict(status="ADMISSION_TIMEOUT", elapsed_s=clock() - started, checks=checks)
    emit(dict(event="admission_end", tag=tag, **result))
    return result


def variants(pair):
    return model.SAFE_VARIANTS if pair % 2 == 1 else model.SAFE_VARIANTS[::-1]


def stable(records):
    for variant in model.SAFE_VARIANTS:
        values = [row["wall_ns"] for row in records if row["variant"] == variant]
        if len(values) < WARM_MIN or abs(values[-1] - values[-2]) > WARM_CHANGE * values[-2]:
            return False
    return True


def summarize(records):
    series = {}
    for variant in model.SAFE_VARIANTS:
        values = [row["wall_ns"] for row in records if row["variant"] == variant]
        if len(values) != MAIN_PAIRS or any(value <= 0 for value in values):
            raise ValueError("A complete positive main series is required for each variant")
        minimum, median, maximum = min(values), statistics.median(values), max(values)
        series[variant] = dict(min_ns=minimum, median_ns=median, max_ns=maximum,
                               relative_range_percent=100 * (maximum - minimum) / median)
    local, locked = (series[key] for key in model.SAFE_VARIANTS)
    delta = locked["median_ns"] - local["median_ns"]
    direction = "различие не установлено"
    if local["max_ns"] < locked["min_ns"]:
        direction = "local быстрее"
    elif locked["max_ns"] < local["min_ns"]:
        direction = "lock быстрее"
    return dict(series=series, lock_minus_local_ns=delta,
                lock_minus_local_percent=100 * delta / local["median_ns"], direction=direction)


def measured_call(variant, blocks):
    start = time.perf_counter_ns()
    result = model.execute(variant, blocks)
    return time.perf_counter_ns() - start, result


def benchmark(fixture, require_ready, emit, *, measure=measured_call):
    def run(phase, pair, position, variant):
        tag = dict(phase=phase, pair=pair, position=position, variant=variant)
        require_ready(tag)
        emit(dict(event="operation_started", **tag))
        try:
            elapsed, actual = measure(variant, fixture.blocks)
        except Exception as error:
            emit(dict(event="operation_result", **tag, status="ERROR",
                      error_type=type(error).__name__, error=str(error)))
            raise
        diff = model.differences(actual, fixture.expected)
        ok = elapsed > 0 and not any(diff.values())
        row = dict(**tag, wall_ns=elapsed, status="PASS" if ok else "FAILED",
                   actual=actual, differences=diff)
        emit(dict(event="operation_result", **row))
        if not ok:
            raise RuntimeError(f"Invalid operation result: {phase}/{variant}/{pair}")
        return row

    for position, variant in enumerate(model.SAFE_VARIANTS, 1):
        run("correctness", 1, position, variant)
    warmups = []
    for pair in range(1, WARM_MAX + 1):
        warmups.extend(run("warmup", pair, position, variant)
                       for position, variant in enumerate(variants(pair), 1))
        if stable(warmups):
            break
    else:
        raise RuntimeError("Warmup did not stabilize; main series was not started")
    rows = [run("main", pair, position, variant)
            for pair in range(1, MAIN_PAIRS + 1)
            for position, variant in enumerate(variants(pair), 1)]
    return dict(warmup_pairs=len(warmups) // len(model.SAFE_VARIANTS), main_pairs=MAIN_PAIRS, **summarize(rows))


def diagnosis(fixtures, emit, save_summary, *, execute=model.execute, repeats=model.STRESS_RUNS):
    witness_valid = False
    counters = {
        variant: dict(planned=repeats, started=0, completed=0, violations=0, errors=0, timeouts=0)
        for variant in model.VARIANTS
    }
    try:
        witness = fixtures["witness"]
        emit(dict(event="witness_started", expected=witness.expected))
        try:
            actual = execute("unsafe", witness.blocks, witness=True)
        except Exception as error:
            emit(dict(event="witness_result",
                      status="TIMEOUT" if isinstance(error, TimeoutError) else "ERROR",
                      error_type=type(error).__name__, error=str(error)))
            raise
        observed_pdf = actual["pdf"]
        witness_valid = (observed_pdf in ((1, 1024), (1, 1088))
                         and model.totals(actual) == dict(count=1, size_bytes=observed_pdf[1])
                         and model.differences(actual, witness.expected)["categories"].keys() == {"pdf"})
        emit(dict(event="witness_result", status="REPRODUCED" if witness_valid else "UNEXPECTED",
                  expected=witness.expected, actual=actual,
                  differences=model.differences(actual, witness.expected)))

        stress = fixtures["stress"]
        for attempt in range(1, repeats + 1):
            order = (attempt - 1) % len(model.VARIANTS)
            for variant in model.VARIANTS[order:] + model.VARIANTS[:order]:
                counter = counters[variant]
                counter["started"] += 1
                emit(dict(event="attempt_started", attempt=attempt, variant=variant))
                try:
                    actual = execute(variant, stress.blocks, stress=True)
                    diff = model.differences(actual, stress.expected)
                except Exception as error:
                    timed_out = isinstance(error, TimeoutError)
                    counter["timeouts" if timed_out else "errors"] += 1
                    outcome = dict(status="TIMEOUT" if timed_out else "ERROR",
                                   error_type=type(error).__name__, error=str(error))
                else:
                    violated = any(diff.values())
                    counter["completed"] += 1
                    counter["violations"] += int(violated)
                    outcome = dict(status="INVARIANT_FAILED" if violated else "PASS",
                                   actual=actual, differences=diff)
                emit(dict(event="attempt_result", attempt=attempt, variant=variant, **outcome))
    finally:
        for counter in counters.values():
            counter["unfinished"] = counter["started"] - counter["completed"] - counter["errors"] - counter["timeouts"]
            counter["not_started"] = counter["planned"] - counter["started"]
            counter["violation_fraction"] = (counter["violations"] / counter["completed"]
                                             if counter["completed"] else None)
        save_summary(dict(witness_reproduced=witness_valid, stress=counters))
    if (not witness_valid or any(counter["completed"] != repeats for counter in counters.values())
            or any(counters[variant]["violations"] for variant in model.SAFE_VARIANTS)):
        raise RuntimeError("Diagnostic expectations were not met; see the saved summary")


def metadata(args, fixtures):
    if (sys.platform != "win32" or platform.python_implementation() != "CPython"
            or sys.version_info[:3] != (3, 12, 13) or sys.gettrace() is not None
            or sys.getprofile() is not None or sys.flags.dev_mode or sys.flags.optimize):
        raise ValueError("Use Windows CPython 3.12.13 without debugger, profiler, -X dev or -O")
    if git("status", "--porcelain"):
        raise ValueError("A clean tracked experiment checkout is required")
    if git("merge-base", "HEAD", EXPECTATIONS_COMMIT) != EXPECTATIONS_COMMIT:
        raise ValueError("The preliminary expectations commit must be in the session history")
    if git("rev-parse", f"HEAD:{EXPECTATIONS_PATH}") != EXPECTATIONS_BLOB:
        raise ValueError("The preliminary expectations have changed")
    hardware = json.loads(ps("Get-CimInstance Win32_Processor | Select-Object Name,"
                             "NumberOfCores,NumberOfLogicalProcessors | ConvertTo-Json -Compress"))
    input_digests = {name: digest(fixture.manifest) for name, fixture in fixtures.items()}
    if any(value != INPUT_DIGESTS[name] for name, value in input_digests.items()):
        raise ValueError("The canonical input manifest has changed")
    return dict(
        protocol=PROTOCOL, mode=args.mode, base=BASE, sha=git("rev-parse", "HEAD"),
        branch=git("branch", "--show-current"), session_id=args.out.name,
        command=[sys.executable, *getattr(sys, "orig_argv", sys.argv)[1:]], cwd=str(ROOT),
        input_sha256=input_digests,
        expectations_commit=EXPECTATIONS_COMMIT, expectations_blob=EXPECTATIONS_BLOB,
        python=platform.python_version(), os=platform.platform(), hardware=hardware,
        uv_lock_blob=git("rev-parse", "HEAD:uv.lock"),
        dependencies=sorted([item.metadata["Name"], item.version] for item in distributions()),
        automatic_thresholds=dict(cpu_percent_max=CPU_MAX, ram_bytes_min=RAM_MIN,
                                  target_free_bytes_min=SPACE_MIN, wait_limit_s=WAIT_LIMIT,
                                  ac_required=True, power_scheme=POWER,
                                  preliminary_seconds=PRELIMINARY_WINDOW,
                                  operation_seconds=OPERATION_WINDOW),
        manual=dict(windows_power_mode=args.windows_power_mode.strip(),
                    laptop_position=args.laptop_position.strip(), cooling=args.cooling.strip()),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("diagnose", "benchmark"))
    parser.add_argument("--out", type=Path, required=True)
    for name in ("windows-power-mode", "laptop-position", "cooling"):
        parser.add_argument(f"--{name}", required=True)
    args = parser.parse_args()
    if not all(value.strip() for value in (args.windows_power_mode, args.laptop_position, args.cooling)):
        parser.error("Describe all three manual conditions")
    args.out = session_target(args.out)
    fixtures = (
        dict(witness=prepare_fixture((model.Attachment(0, model.MIMES[0], 1024),
                                      model.Attachment(1, model.MIMES[0], 1088)), 2),
             stress=prepare_fixture(model.prepare(model.STRESS_SIZE), model.WORKERS))
        if args.mode == "diagnose" else
        dict(benchmark=prepare_fixture(model.prepare(model.BENCH_SIZE), model.WORKERS))
    )
    meta = metadata(args, fixtures)
    out = new_session(args.out)
    identity = {key: meta[key] for key in ("session_id", "mode", "sha", "protocol", "input_sha256")}
    write_json(out / "conditions.json", {**meta, "conditions_sha256": digest(meta)})
    for name, fixture in fixtures.items():
        write_json(out / f"input-{name}.json", dict(input_sha256=meta["input_sha256"][name],
                                                  manifest=fixture.manifest, expected=fixture.expected))
    def probe(seconds):
        return sample(seconds, out.anchor)

    emit_probe = journal(out / "admission.jsonl", identity)
    emit = journal(out / "operations.jsonl", identity)
    status = "FAILED"
    try:
        preliminary = admission(probe, PRELIMINARY_WINDOW, emit_probe, tag=dict(phase="preliminary"))
        write_json(out / "preliminary.json", {**identity, "finished_utc": now(), **preliminary})
        if preliminary["status"] != "READY":
            raise RuntimeError(f"Preliminary admission: {preliminary['status']}")

        def require_ready(tag):
            result = admission(probe, OPERATION_WINDOW, emit_probe, tag=tag)
            if result["status"] != "READY":
                raise RuntimeError(f"{tag}: {result['status']}")

        if args.mode == "diagnose":
            diagnosis(fixtures, emit, lambda value: write_json(out / "summary.json", value))
        else:
            result = benchmark(fixtures["benchmark"], require_ready, emit)
            write_json(out / "summary.json", result)
        status = "COMPLETED"
        print(f"{status}: {out}")
        return 0
    except (Exception, KeyboardInterrupt) as error:
        status = "INTERRUPTED" if isinstance(error, KeyboardInterrupt) else "FAILED"
        emit(dict(event="session_error", status=status, error_type=type(error).__name__, error=str(error)))
        print(f"{status}: {error}. Evidence: {out}", file=sys.stderr)
        return 130 if status == "INTERRUPTED" else 1
    finally:
        write_json(out / "status.json", {**identity, "status": status, "finished_utc": now()})
        write_json(out / "artifact-manifest.json", dict(algorithm="sha256", files=manifest_for(out)))


if __name__ == "__main__":
    raise SystemExit(main())
