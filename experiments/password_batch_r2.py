"""Opt-in R2 timing protocol; --check-only and --summarize do not run Argon2."""
import argparse
import csv
import ctypes
from datetime import datetime, timezone
from functools import partial
import hashlib
from importlib.metadata import distributions, version
import json
import math
import multiprocessing
import os
from pathlib import Path
import platform
import re
import statistics
import subprocess
import sys
import time
import uuid

from experiments import password_batch as r1

BASE = "ca02219b456e01b8a233285e0b0eb95743c803a7"
EXPECTATIONS_COMMIT = "b4a4415c92b0c107238763f1971d9b780eb24a1b"
EXPECTATIONS_PATH = "docs/mdk01.04/pz04/student/r2/EXPECTATIONS.md"
EXPECTATIONS_BLOB = "5dbd1835ce8b9840b4b6c223f8cfd88c64fab2d6"
ROOT = Path(__file__).resolve().parents[1]
CASES, EXPECTED = r1.CASES * 4, r1.EXPECTED * 4
INPUT_SHA256 = "6170b8398ebb4f18bd170cedab4426a428de4c3448ddd532896eb3c7abdb6491"
VARIANTS = ("sequential", "parallel-1", "parallel-2", "parallel-4", "parallel-8", "parallel-12")
POWER_SCHEME = "381b4222-f694-41f0-9685-ff5bb260df2e"
MIN_RAM = 3 * 1024**3
MAX_CPU = 5.0
CPU_WAIT_SECONDS = 120.0
REPEATS = 6
MIN_WARMUPS, MAX_WARMUPS, WARMUP_CHANGE = 2, 6, 0.05


def now():
    return datetime.now(timezone.utc).isoformat()


def order(round_number):
    offset = round_number % len(VARIANTS)
    return VARIANTS[offset:] + VARIANTS[:offset]


def workers(variant):
    return None if variant == "sequential" else int(variant.split("-")[1])


def distribution():
    assert len(CASES) == len(EXPECTED) == 288 and r1.input_digest(CASES) == INPUT_SHA256
    result = {}
    for variant in VARIANTS[1:]:
        blocks = r1.partition(CASES, workers(variant))
        costs = [sum(index % 6 in (0, 1) for index, _ in block) for block in blocks]
        if sum(costs) != 96 or len(set(costs)) != 1:
            raise ValueError("Expensive operations are not balanced")
        result[variant] = {"records_per_block": [len(b) for b in blocks], "heavy_per_block": costs}
    return result


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args],
                                   env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"}).decode().strip()


def metadata(idle_seconds):
    errors = []
    if sys.version_info[:3] != (3, 12, 13) or platform.python_implementation() != "CPython":
        errors.append("CPython 3.12.13 is required by this protocol")
    if sys.platform != "win32":
        errors.append("This machine protocol requires Windows")
    if sys.gettrace() is not None or sys.flags.dev_mode:
        errors.append("Debugger and development mode must be disabled")
    if git("status", "--porcelain", "--untracked-files=all"):
        errors.append("Working tree must be clean")
    if git("rev-parse", f"{BASE}:experiments/password_batch.py") != git("rev-parse", "HEAD:experiments/password_batch.py"):
        errors.append("R1 implementation differs from the accepted base")
    if git("rev-parse", f"{BASE}:app/auth/passwords.py") != git("rev-parse", "HEAD:app/auth/passwords.py"):
        errors.append("Password verifier differs from the accepted base")
    if git("rev-parse", f"{BASE}:uv.lock") != git("rev-parse", "HEAD:uv.lock"):
        errors.append("Dependency lock differs from the registered base")
    # Squash integration may omit the original commit from ancestry; its
    # registered document must still be exactly the preregistered Git object.
    expectations_in_history = subprocess.run(["git", "-C", str(ROOT), "merge-base", "--is-ancestor", EXPECTATIONS_COMMIT, "HEAD"], capture_output=True).returncode == 0
    if git("rev-parse", f"HEAD:{EXPECTATIONS_PATH}") != EXPECTATIONS_BLOB:
        errors.append("Expectations differ from the preregistered document")
    cpu = {}
    if sys.platform == "win32":
        command = "$c=Get-CimInstance Win32_Processor; [pscustomobject]@{Name=$c.Name;NumberOfCores=$c.NumberOfCores;NumberOfLogicalProcessors=$c.NumberOfLogicalProcessors;TotalPhysicalMemory=(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory} | ConvertTo-Json -Compress"
        cpu = json.loads(subprocess.check_output(["powershell", "-NoProfile", "-NonInteractive", "-Command", command], creationflags=subprocess.CREATE_NO_WINDOW))
        if "i5-13420H" not in cpu.get("Name", "") or cpu.get("NumberOfCores") != 8 or cpu.get("NumberOfLogicalProcessors") != 12:
            errors.append("Hardware differs from the registered machine")
    dependencies = {n: version(n) for n in ("argon2-cffi", "argon2-cffi-bindings", "pytest")}
    if dependencies["argon2-cffi"] != "25.1.0":
        errors.append("Unexpected Argon2 binding version")
    return {"protocol": "r2-cpu-v2", "created_utc": now(), "code_commit": git("rev-parse", "HEAD"), "base_commit": BASE,
            "expectations_commit": EXPECTATIONS_COMMIT, "python": platform.python_version(),
            "expectations_blob": EXPECTATIONS_BLOB, "expectations_commit_in_history": expectations_in_history,
            "os": platform.platform(), "cpu": cpu, "dependencies": dependencies,
            "installed_packages": dict(sorted((d.metadata["Name"], d.version) for d in distributions())),
            "lock_sha256": hashlib.sha256((ROOT / "uv.lock").read_bytes()).hexdigest(),
            "expectations_sha256": hashlib.sha256((ROOT / EXPECTATIONS_PATH).read_bytes()).hexdigest(),
            "input_sha256": INPUT_SHA256, "records": 288, "heavy": 96, "true": 48,
            "distribution": distribution(), "idle_seconds": idle_seconds, "minimum_ram_bytes": MIN_RAM,
            "max_background_cpu_percent": MAX_CPU, "power_scheme": POWER_SCHEME,
            "cpu_wait_limit_s": CPU_WAIT_SECONDS,
            "minimum_warmups": MIN_WARMUPS, "maximum_warmups": MAX_WARMUPS,
            "warmup_relative_change": WARMUP_CHANGE, "main_repeats": REPEATS,
            "clock": "time.perf_counter_ns", "clock_resolution_s": time.get_clock_info("perf_counter").resolution,
            "errors": errors}


def power():
    if sys.platform != "win32":
        raise RuntimeError("Power probe is only implemented for the registered Windows machine")
    class Status(ctypes.Structure):
        _fields_ = [("ac", ctypes.c_byte), ("flags", ctypes.c_byte),
                    ("percent", ctypes.c_byte), ("reserved", ctypes.c_byte),
                    ("life", ctypes.c_ulong), ("full_life", ctypes.c_ulong)]
    status = Status()
    call = ctypes.WinDLL("kernel32", use_last_error=True).GetSystemPowerStatus
    call.argtypes, call.restype = [ctypes.POINTER(Status)], ctypes.c_int
    if not call(ctypes.byref(status)):
        raise ctypes.WinError(ctypes.get_last_error())
    output = subprocess.check_output(["powercfg", "/GETACTIVESCHEME"], creationflags=subprocess.CREATE_NO_WINDOW)
    match = re.search(rb"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", output)
    if match is None:
        raise RuntimeError("Active power scheme is unknown")
    return {"ac_online": status.ac == 1, "power_scheme": match.group().decode().lower()}


def cpu_times():
    if sys.platform != "win32":
        raise RuntimeError("CPU probe is only implemented for Windows")
    idle, kernel, user = ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_ulonglong()
    call = ctypes.WinDLL("kernel32", use_last_error=True).GetSystemTimes
    call.argtypes = [ctypes.POINTER(ctypes.c_ulonglong)] * 3
    call.restype = ctypes.c_int
    if not call(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
        raise ctypes.WinError(ctypes.get_last_error())
    return idle.value, kernel.value + user.value


def snapshot(idle_seconds=None):
    result = {"utc": now(), **power(), "ram_bytes": r1.available_memory()}
    if idle_seconds is not None:
        first = cpu_times()
        time.sleep(idle_seconds)  # Outside the timed operation, before every attempt.
        last = cpu_times()
        total = last[1] - first[1]
        if total <= 0:
            raise RuntimeError("CPU sampling interval is invalid")
        result["background_cpu_percent"] = 100 * (1 - (last[0] - first[0]) / total)
        result.update(power())
        result["ram_bytes"] = r1.available_memory()
    return result


def violations(state, *, before=False):
    reasons = []
    if state.get("ram_bytes", 0) < MIN_RAM:
        reasons.append("Less than 3 GiB RAM available")
    if state.get("ac_online") is not True:
        reasons.append("AC power is required")
    if state.get("power_scheme") != POWER_SCHEME:
        reasons.append("Active power scheme changed")
    if before and not 0 <= state.get("background_cpu_percent", -1) <= MAX_CPU:
        reasons.append("Background CPU exceeds 5% or is unknown")
    return reasons


def operation(variant):
    # Resolve variant/arguments before starting the timer.
    return partial(r1.sequential, CASES) if variant == "sequential" else partial(r1.parallel, CASES, workers=workers(variant))


def admission(probe, idle_seconds, emit, *, monotonic=time.monotonic):
    """Retry only high CPU, before execution; persist each probe immediately."""
    start = monotonic()
    count = 0
    last = None
    while True:
        elapsed = monotonic() - start
        remaining = CPU_WAIT_SECONDS - elapsed
        if remaining <= 0:
            return {"status": "CPU_WAIT_TIMEOUT", "before": last,
                    "admission_checks": count, "admission_elapsed_s": elapsed}
        count += 1
        interval = min(idle_seconds, remaining)
        emit({"event": "probe_started", "check": count, "utc": now(),
              "elapsed_s": elapsed, "sample_seconds": interval})
        try:
            last = probe(interval)
        except Exception as error:
            emit({"event": "probe_result", "check": count, "utc": now(),
                  "elapsed_s": monotonic() - start, "status": "PROBE_ERROR",
                  "error_type": type(error).__name__, "error": str(error)})
            raise
        elapsed = monotonic() - start
        strict = violations(last)
        cpu = last.get("background_cpu_percent")
        valid = type(cpu) in (int, float) and math.isfinite(cpu) and 0 <= cpu <= 100
        if strict or not valid:
            status = "CONDITION_FAILED"
        elif elapsed > CPU_WAIT_SECONDS:
            status = "CPU_WAIT_TIMEOUT"
        else:
            status = "READY" if cpu <= MAX_CPU else "CPU_BUSY"
        reasons = strict + ([] if valid else ["Background CPU probe is invalid"])
        if valid and cpu > MAX_CPU:
            reasons.append("Background CPU exceeds 5%")
        emit({"event": "probe_result", "check": count, "utc": now(),
              "elapsed_s": elapsed, "status": status, "state": last, "reasons": reasons})
        if status != "CPU_BUSY":
            return {"status": status, "before": last, "admission_checks": count,
                    "admission_elapsed_s": elapsed, "reasons": reasons}


def stable(records):
    for variant in VARIANTS:
        times = [r["elapsed_ns"] for r in records if r["variant"] == variant]
        if len(times) < MIN_WARMUPS or abs(times[-1] - times[-2]) / times[-2] > WARMUP_CHANGE:
            return False
    return True


def predicted(variant):
    p = workers(variant)
    if p is None:
        return {"ideal_speedup": 1.0, "conditional_speedup": 1.0,
                "forecast_speedup": 1.0, "forecast_efficiency": 1.0}
    forecast = 1 / (0.10 + 0.90 / min(p, 2) + 0.15 + 0.05 * p)
    return {"ideal_speedup": float(p), "conditional_speedup": 1 / (0.10 + 0.90 / p),
            "forecast_speedup": forecast, "forecast_efficiency": forecast / p}


def condition_digest(meta):
    return hashlib.sha256(json.dumps(meta, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()


def summarize(records):
    # Never discard failures, unfinished attempts or missing/duplicated slots.
    starts = [r for r in records if r["event"] == "started"]
    results = [r for r in records if r["event"] == "result"]
    expected_order = [(r, v) for r in range(REPEATS) for v in order(r)]
    identities = {(r.get("session_id"), r.get("conditions_sha256")) for r in records}
    if (len(identities) != 1 or any(None in pair for pair in identities)
            or [(r["round"], r["variant"]) for r in starts] != expected_order
            or [(r["round"], r["variant"]) for r in results] != expected_order
            or any(r["status"] != "PASS" or r["elapsed_ns"] <= 0
                   or r.get("matches_expected") is not True or r.get("result") != list(EXPECTED)
                   or any(type(v) is not bool for v in r.get("result", [])) for r in results)):
        raise ValueError("Series is incomplete or contains failed attempts; no comparative summary")
    rows = []
    for v in VARIANTS:
        values = [r["elapsed_ns"] / 1e9 for r in results if r["variant"] == v]
        median = statistics.median(values)
        rows.append({"variant": v, "workers": workers(v), "n": len(values), "raw_seconds": values,
                     "minimum_s": min(values), "median_s": median, "maximum_s": max(values),
                     "relative_range": (max(values) - min(values)) / median})
    baseline = rows[0]
    for row in rows:
        speedup = baseline["median_s"] / row["median_s"]
        p = row["workers"]
        f = None if p in (None, 1) else (1 / speedup - 1 / p) / (1 - 1 / p)
        different = row["maximum_s"] < baseline["minimum_s"] or baseline["maximum_s"] < row["minimum_s"]
        row.update(speedup=speedup, efficiency=speedup / (p or 1), f_hat=f,
                   **predicted(row["variant"]),
                   amdahl_range_compatible=None if f is None else 0 <= f <= 1,
                   comparison="baseline" if p is None else ("non-overlapping ranges" if different else "difference not established"),
                   model_note="f_hat is an effective model estimate, not a measured code fraction; out-of-range values are retained")
    return rows


def save_summary(out):
    state = json.loads((out / "status.json").read_text(encoding="utf8"))
    if state["status"] != "COMPLETED":
        raise ValueError("Session is not complete; raw attempts are preserved")
    records = [json.loads(s) for s in (out / "main.jsonl").read_text(encoding="utf8").splitlines()]
    meta = json.loads((out / "conditions.json").read_text(encoding="utf8"))
    if any(r.get("session_id") != meta["session_id"] or r.get("conditions_sha256") != condition_digest(meta) for r in records):
        raise ValueError("Raw records do not match the session conditions")
    rows = summarize(records)
    (out / "summary.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    fields = [k for k in rows[0] if k != "raw_seconds"]
    with (out / "summary.csv").open("w", encoding="utf8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows({k: r[k] for k in fields} for r in rows)
    return rows


def run(out, meta, *, execute=None, before=None, after=None, clock=time.perf_counter_ns,
        monotonic=time.monotonic):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)  # Do not overwrite or mix sessions.
    meta = {**meta, "session_id": uuid.uuid4().hex}
    digest = condition_digest(meta)
    (out / "conditions.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    probe = snapshot if before is None else lambda seconds: before()
    after = after or snapshot
    state = {"status": "RUNNING", "started_utc": now()}
    warmups = []
    ordinal = 0

    def attempt(phase, round_number, variant):
        nonlocal ordinal
        ordinal += 1
        path = out / (phase + ".jsonl")
        record = {"event": "started", "ordinal": ordinal, "phase": phase, "round": round_number,
                  "variant": variant, "workers": workers(variant), "utc": now(),
                  "session_id": meta["session_id"], "conditions_sha256": digest}
        def append(value):
            with path.open("a", encoding="utf8") as stream:
                stream.write(json.dumps(value, ensure_ascii=False) + "\n")
                stream.flush()
        append(record)
        record = {**record, "event": "result", "status": "PROBE_ERROR", "elapsed_ns": None}
        try:
            def emit_probe(value):
                value = {**value, "ordinal": ordinal, "phase": phase, "round": round_number,
                         "variant": variant, "session_id": meta["session_id"],
                         "conditions_sha256": digest}
                with (out / "admission.jsonl").open("a", encoding="utf8") as stream:
                    stream.write(json.dumps(value, ensure_ascii=False) + "\n")
                    stream.flush()
            admitted = admission(probe, meta["idle_seconds"], emit_probe, monotonic=monotonic)
            record.update(admitted)
            if admitted["status"] != "READY":
                return record
            record["status"] = "PROBE_ERROR"
            timed = phase != "correctness"
            call = operation(variant) if execute is None else partial(execute, variant)
            record["operation_start_utc"] = now()
            start = clock() if timed else None
            end = start
            try:
                result = call()
            except BaseException as error:
                end = clock() if timed else None
                record.update(status="EXCEPTION", error_type=type(error).__name__, error=str(error))
                if isinstance(error, (KeyboardInterrupt, SystemExit)):
                    raise
            else:
                end = clock() if timed else None
                matches = type(result) is tuple and result == EXPECTED and all(type(x) is bool for x in result)
                record.update(status="PASS" if matches else "WRONG_RESULT", matches_expected=matches,
                              result=list(result) if isinstance(result, (tuple, list)) else repr(result))
            finally:
                if timed:
                    record["elapsed_ns"] = end - start
                record["operation_end_utc"] = now()
            if timed and record["elapsed_ns"] <= 0:
                record["status"] = "INVALID_TIME"
            record["after"] = after()
            problems = violations(record["after"])
            if problems:
                record["postcondition_failures"] = problems
                if record["status"] == "PASS":
                    record["status"] = "CONDITION_FAILED"
            return record
        except Exception as error:
            record.update(probe_error_type=type(error).__name__, probe_error=str(error))
            if record["status"] == "PASS":
                record["status"] = "PROBE_ERROR"
            return record
        finally:
            append(record)

    def one_round(phase, number):
        for variant in order(number):
            record = attempt(phase, number, variant)
            if record["status"] != "PASS":
                raise RuntimeError(f"{phase}/{variant}: {record['status']}; session stopped")
            if phase == "warmup":
                warmups.append(record)

    try:
        if meta["errors"]:
            raise RuntimeError("; ".join(meta["errors"]))
        one_round("correctness", 0)  # Full vector equality before any timing.
        for number in range(MAX_WARMUPS):
            one_round("warmup", number)
            if stable(warmups):
                break
        else:
            raise RuntimeError("Warmup did not stabilize within six rounds")
        for number in range(REPEATS):
            one_round("main", number)
        state["status"] = "COMPLETED"
    except BaseException as error:
        state.update(status="FAILED", error_type=type(error).__name__, error=str(error))
        if isinstance(error, (KeyboardInterrupt, SystemExit)):
            raise
    finally:
        state["finished_utc"] = now()
        (out / "status.json").write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    if state["status"] == "COMPLETED":
        try:
            save_summary(out)
        except Exception as error:
            state.update(status="FAILED", error_type=type(error).__name__, error=str(error))
            (out / "status.json").write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    return state


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--out", type=Path)
    group.add_argument("--check-only", action="store_true")
    group.add_argument("--summarize", type=Path)
    parser.add_argument("--idle-seconds", type=int, default=5)
    args = parser.parse_args()
    if args.idle_seconds < 1:
        parser.error("--idle-seconds must be positive")
    if args.out and args.out.resolve().is_relative_to(ROOT):
        parser.error("Raw sessions must be stored outside the checkout")
    if args.summarize:
        print(json.dumps(save_summary(args.summarize), ensure_ascii=False, indent=2))
        return 0
    try:
        meta = metadata(args.idle_seconds)
    except Exception as error:
        meta = {"created_utc": now(), "idle_seconds": args.idle_seconds,
                "errors": [f"Metadata probe failed: {type(error).__name__}: {error}"]}
    if args.check_only:
        checks = []
        try:
            admitted = admission(snapshot, args.idle_seconds, checks.append)
            state = admitted["before"]
            reasons = meta["errors"] + ([] if admitted["status"] == "READY" else [admitted["status"], *admitted.get("reasons", [])])
        except Exception as error:
            state = {"probe_error": f"{type(error).__name__}: {error}"}
            reasons = meta["errors"] + [state["probe_error"]]
        print(json.dumps({"metadata": meta, "probe": state, "admission_checks": checks,
                          "ready": not reasons, "reasons": reasons}, ensure_ascii=False, indent=2))
        return int(bool(reasons))
    state = run(args.out, meta)
    print(json.dumps(state, ensure_ascii=False, indent=2))
    return int(state["status"] != "COMPLETED")


if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main())
