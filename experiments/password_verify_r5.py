"""Opt-in Windows baseline for one production verifier call with synthetic input."""
import argparse
import base64
from datetime import datetime, timezone
import hashlib
from importlib.metadata import distributions, version
import json
import math
from pathlib import Path
import platform
from statistics import median
import sys
import time

from argon2 import Type, extract_parameters

from app.auth.passwords import Argon2PasswordVerifier
from experiments.attachment_batch_r3 import isolated_path
from experiments.attachment_batch_r3_run import POWER, ROOT, cpu_times, git, ps, resources

DOCS = Path("docs/mdk01.04/pz04/student/r5")
BASE = "ca6cd21a202d1157764fa8aa98099fd2cadb6cd3"
PROTOCOL = "r5-baseline-v1"
HYPOTHESIS = "48f9d239e362e3ef0e433ca79975804e6c433836"
INPUT_SHA = "fd4d8df860fd03e6da2d42ef3666e39cd35488a3c55d36e127cbec975bd3a10f"
WINDOW_PRE, WINDOW_CALL, WAIT_LIMIT = 30, 5, 120
RAM_MIN, SPACE_MIN, CPU_MAX = 3 * 1024**3, 1024**3, 5
WARM_MIN, WARM_MAX, WARM_CALLS, MAIN_CALLS = 2, 6, 3, 20
WARM_CHANGE = 0.05
LIBRARIES = {"argon2-cffi": "25.1.0", "argon2-cffi-bindings": "26.1.0", "cffi": "2.1.1"}
PARAMETERS = dict(type="argon2id", version=19, memory_cost=65536, time_cost=3, parallelism=4,
                  salt_len=16, hash_len=32, encoding="utf-8")


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(payload):
    data = json.dumps(payload, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(data).hexdigest()


def load_input(path=ROOT / DOCS / "INPUT-MANIFEST.json"):
    manifest = json.loads(path.read_bytes())
    fixture = manifest["fixture"]
    if digest(fixture) != manifest["input_sha256"] or manifest["input_sha256"] != INPUT_SHA:
        raise ValueError("Pinned input SHA-256 mismatch")
    params = extract_parameters(fixture["phc"])
    encoded_salt = fixture["phc"].split("$")[4]
    salt = base64.b64decode(encoded_salt + "=" * (-len(encoded_salt) % 4), validate=True)
    observed = dict(type="argon2id" if params.type == Type.ID else params.type.name, version=params.version,
                    memory_cost=params.memory_cost, time_cost=params.time_cost, parallelism=params.parallelism,
                    salt_len=params.salt_len, hash_len=params.hash_len, encoding="utf-8")
    if observed != PARAMETERS or fixture["parameters"] != PARAMETERS or salt.hex() != fixture["salt_hex"]:
        raise ValueError("PHC and pinned fixture parameters differ")
    return manifest


def session_target(path):
    if Path.cwd().resolve() != ROOT.resolve():
        raise ValueError("Run from the checkout root so the application's storage path is resolved correctly")
    target = isolated_path(path)
    root = ROOT.resolve()
    if target.is_relative_to(root) or root.is_relative_to(target):
        raise ValueError("Session directory and checkout must be disjoint")
    if target.exists() or not target.parent.is_dir():
        raise ValueError("Session directory must be new and have an existing parent")
    return target


def new_session(path):
    target = session_target(path)
    target.mkdir(exist_ok=False)
    return target


def write_json(path, value):
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, indent=2, ensure_ascii=False)
        stream.write("\n")


def journal(path, identity):
    def emit(row):
        with path.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps({**identity, "utc": now(), **row}, ensure_ascii=False) + "\n")
    return emit


def artifacts(path):
    checksums = {}
    for item in sorted(path.iterdir()):
        if item.is_file():
            with item.open("rb") as stream:
                checksums[item.name] = hashlib.file_digest(stream, "sha256").hexdigest()
    return dict(algorithm="sha256", files=checksums)


def violations(state):
    checks = [
        (state.get("ram_bytes", 0) >= RAM_MIN, "Less than 3 GiB RAM available"),
        (state.get("free_bytes", 0) >= SPACE_MIN, "Less than 1 GiB free on the output volume"),
        (state.get("ac_online") is True, "AC power is required"),
        (state.get("power_scheme") == POWER, "Balanced power scheme is required"),
    ]
    return [reason for ok, reason in checks if not ok]


def sample(seconds, volume):
    initial = resources(volume)
    if violations(initial):
        return initial
    started = time.monotonic()
    first = cpu_times()
    time.sleep(seconds)
    last = cpu_times()
    elapsed = time.monotonic() - started
    idle, total = last[0] - first[0], last[1] - first[1]
    if total <= 0 or not 0 <= idle <= total:
        raise ValueError("Invalid system CPU counters")
    return dict(**resources(volume), initial_resources=initial, cpu_percent=100 * (total - idle) / total,
                cpu_raw_start=first, cpu_raw_end=last, sample_elapsed_s=elapsed)


def admission(probe, window, emit, tag, *, clock=time.monotonic):
    started = clock()
    count = 0
    while clock() - started + window <= WAIT_LIMIT:
        count += 1
        emit(dict(event="probe_started", tag=tag, check=count, sample_seconds=window,
                  elapsed_s=clock() - started))
        try:
            state = probe(window)
            reasons = list(dict.fromkeys(violations(state) + violations(state.get("initial_resources", state))))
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
            outcome = dict(status=status, state=state, reasons=reasons, elapsed_s=elapsed, checks=count)
        except Exception as error:
            outcome = dict(status="PROBE_ERROR", elapsed_s=clock() - started, checks=count,
                           error_type=type(error).__name__, error=str(error))
        emit(dict(event="probe_result", tag=tag, **outcome))
        if outcome["status"] != "CPU_BUSY":
            return outcome
    outcome = dict(status="ADMISSION_TIMEOUT", elapsed_s=clock() - started, checks=count)
    emit(dict(event="admission_end", tag=tag, **outcome))
    return outcome


def measure_call(verify, password, phc, *, clock=time.perf_counter_ns):
    """Reusable timing boundary for baseline and a later comparison."""
    start = clock()
    result = verify(password, phc)
    return clock() - start, result


def summarize(values):
    if len(values) != MAIN_CALLS or any(value <= 0 for value in values):
        raise ValueError("A complete positive main series is required")
    lo, mid, hi = min(values), median(values), max(values)
    return dict(min_ns=lo, median_ns=mid, max_ns=hi, relative_range_percent=100 * (hi - lo) / mid)


def run_baseline(verify, fixture, require_ready, emit, *, measure=measure_call):
    password, phc = fixture["password"], fixture["phc"]

    def trial(tag, inputs, expected, *, timed):
        require_ready(tag)
        emit(dict(event="call_started", **tag))
        try:
            if timed:
                elapsed, actual = measure(verify, *inputs)
            else:
                elapsed, actual = None, verify(*inputs)
        except Exception as error:
            emit(dict(event="call_result", status="ERROR", error_type=type(error).__name__,
                      error=str(error), **tag))
            raise
        ok = actual is expected and (not timed or elapsed > 0)
        emit(dict(event="call_result", status="PASS" if ok else "FAILED",
                  expected=expected, actual=actual, wall_ns=elapsed, **tag))
        if not ok:
            raise RuntimeError(f"Incorrect verifier result: {tag}")
        return elapsed

    cases = (
        ("correct_password", (password, phc), True),
        ("wrong_password", ("Wrong123", phc), False),
        ("empty_password", ("", phc), False),
        ("empty_hash", (password, ""), False),
        ("malformed_hash", (password, "malformed"), False),
    )
    for name, inputs, expected in cases:
        trial(dict(phase="correctness", case=name), inputs, expected, timed=False)
    medians = []
    for block in range(1, WARM_MAX + 1):
        times = [trial(dict(phase="warmup", block=block, position=i), (password, phc), True, timed=True)
                 for i in range(1, WARM_CALLS + 1)]
        medians.append(median(times))
        change = abs(medians[-1] - medians[-2]) / medians[-2] if block > 1 else None
        stable = block >= WARM_MIN and change <= WARM_CHANGE
        emit(dict(event="warmup_block_result", phase="warmup", block=block,
                  median_ns=medians[-1], relative_change=change, stabilized=stable))
        if stable:
            break
    else:
        raise RuntimeError("Warmup did not stabilize; main series was not started")
    times = [trial(dict(phase="main", repeat=i), (password, phc), True, timed=True)
             for i in range(1, MAIN_CALLS + 1)]
    return dict(main_calls=len(times), warmup_blocks=len(medians), warmup_medians_ns=medians,
                **summarize(times))


def metadata(args, input_manifest):
    if (sys.platform != "win32" or platform.python_implementation() != "CPython"
            or sys.version_info[:3] != (3, 12, 13) or sys.gettrace() is not None
            or sys.getprofile() is not None or sys.flags.dev_mode or sys.flags.optimize):
        raise ValueError("Use Windows CPython 3.12.13 without debugger, profiler, -X dev or -O")
    if git("status", "--porcelain"):
        raise ValueError("A clean tracked checkout is required")
    if git("merge-base", "HEAD", HYPOTHESIS) != HYPOTHESIS:
        raise ValueError("The pinned hypothesis must be in the session history")
    for filename in ("EXPECTATIONS.md", "CONDITIONS.md", "INPUT-MANIFEST.json"):
        path = (DOCS / filename).as_posix()
        if git("rev-parse", f"HEAD:{path}") != git("rev-parse", f"{HYPOTHESIS}:{path}"):
            raise ValueError(f"The pinned document has changed: {filename}")
    if {name: version(name) for name in LIBRARIES} != LIBRARIES:
        raise ValueError("Restore the Argon2 environment from uv.lock")
    hardware = json.loads(ps(
        "$cpu=Get-CimInstance Win32_Processor | Select-Object Name,NumberOfCores,NumberOfLogicalProcessors; "
        "@{cpu=@($cpu); total_ram_bytes=(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory} "
        "| ConvertTo-Json -Compress -Depth 4"
    ))
    return dict(
        protocol=PROTOCOL, base=BASE, sha=git("rev-parse", "HEAD"), branch=git("branch", "--show-current"),
        hypothesis_commit=HYPOTHESIS, session_id=args.out.name, input_sha256=input_manifest["input_sha256"],
        command=[sys.executable, *getattr(sys, "orig_argv", sys.argv)[1:]], cwd=str(ROOT),
        python=platform.python_version(), os=platform.platform(), hardware=hardware,
        uv_lock_blob=git("rev-parse", "HEAD:uv.lock"),
        dependencies=sorted([item.metadata["Name"], item.version] for item in distributions()),
        automatic_thresholds=dict(cpu_percent_max=CPU_MAX, ac_required=True, power_scheme=POWER,
                                  ram_bytes_min=RAM_MIN, free_bytes_min=SPACE_MIN, wait_limit_s=WAIT_LIMIT,
                                  preliminary_seconds=WINDOW_PRE, call_seconds=WINDOW_CALL),
        clock="time.perf_counter_ns",
        manual=dict(windows_power_mode=args.windows_power_mode.strip(),
                    laptop_position=args.laptop_position.strip(), cooling=args.cooling.strip()),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    for name in ("windows-power-mode", "laptop-position", "cooling"):
        parser.add_argument(f"--{name}", required=True)
    args = parser.parse_args()
    if not all(value.strip() for value in (args.windows_power_mode, args.laptop_position, args.cooling)):
        parser.error("Describe all three manual conditions")
    args.out = session_target(args.out)
    input_manifest = load_input()
    meta = metadata(args, input_manifest)
    conditions_sha = digest(meta)
    verifier = Argon2PasswordVerifier()
    out = new_session(args.out)
    identity = {key: meta[key] for key in ("session_id", "sha", "protocol", "hypothesis_commit", "input_sha256")}
    identity["conditions_sha256"] = conditions_sha
    emit_probe = journal(out / "admission.jsonl", identity)
    emit_call = journal(out / "operations.jsonl", identity)

    def probe(seconds):
        return sample(seconds, out.anchor)

    def require_ready(tag):
        result = admission(probe, WINDOW_CALL, emit_probe, tag)
        if result["status"] != "READY":
            raise RuntimeError(f"{tag}: {result['status']}")

    status, exit_code = "FAILED", 1
    try:
        write_json(out / "conditions.json", {**meta, "conditions_sha256": conditions_sha})
        write_json(out / "input.json", input_manifest)
        preliminary = admission(probe, WINDOW_PRE, emit_probe, dict(phase="preliminary"))
        write_json(out / "preliminary.json", {**identity, "finished_utc": now(), **preliminary})
        if preliminary["status"] != "READY":
            raise RuntimeError(f"Preliminary admission: {preliminary['status']}")
        result = run_baseline(verifier.verify, input_manifest["fixture"], require_ready, emit_call)
        write_json(out / "summary.json", {**identity, **result})
        status, exit_code = "COMPLETED", 0
    except (Exception, KeyboardInterrupt) as error:
        if isinstance(error, KeyboardInterrupt):
            status, exit_code = "INTERRUPTED", 130
        emit_call(dict(event="session_error", status=status, error_type=type(error).__name__, error=str(error)))
        print(f"{status}: {error}. Evidence: {out}", file=sys.stderr)
    finally:
        write_json(out / "status.json", {**identity, "finished_utc": now(), "status": status})
        write_json(out / "artifact-manifest.json", artifacts(out))
    if exit_code == 0:
        print(f"{status}: {out}")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
