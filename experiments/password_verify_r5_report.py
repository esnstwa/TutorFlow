"""Verify the archived R5 baseline using only its files and the Python standard library."""
import argparse
import base64
from collections import Counter
from datetime import datetime
import hashlib
from itertools import pairwise
import json
import math
import re
from pathlib import Path, PureWindowsPath
from statistics import median
import sys

DOCS = Path(__file__).resolve().parents[1] / "docs/mdk01.04/pz04/student/r5"
ARCHIVE = DOCS / "evidence/baseline"
SHA = "ed7bf025c2bf31d27ac4a5f0eccfd8370b1e640e"
HYPOTHESIS = "48f9d239e362e3ef0e433ca79975804e6c433836"
SESSION = "TutorFlow-pz04-r5-baseline-20261229-204747-684"
PROTOCOL = "r5-baseline-v1"
INPUT_SHA = "fd4d8df860fd03e6da2d42ef3666e39cd35488a3c55d36e127cbec975bd3a10f"
CONDITIONS_SHA = "eff675c28515edb9ed68013da6a150966a22ae662bf1dfe638f3db12913675a2"
MANIFEST_SHA = "d4d14a06d4bc494e63900ce44ed83d4e1cc72049c516716387f694b4bb80982f"
FILES = {"admission.jsonl", "conditions.json", "input.json", "operations.jsonl",
         "preliminary.json", "status.json", "summary.json"}
EXPECTED_CASES = {"correct_password": True, "wrong_password": False, "empty_password": False,
                  "empty_hash": False, "malformed_hash": False}
THRESHOLDS = dict(cpu_percent_max=5, ac_required=True, power_scheme="381b4222-f694-41f0-9685-ff5bb260df2e",
                  ram_bytes_min=3 * 1024**3, free_bytes_min=1024**3, wait_limit_s=120,
                  preliminary_seconds=30, call_seconds=5)
PARAMETERS = dict(type="argon2id", version=19, memory_cost=65536, time_cost=3, parallelism=4,
                  salt_len=16, hash_len=32, encoding="utf-8")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(value):
    canonical = json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(canonical).hexdigest()


def read_archive(path):
    names = FILES | {"artifact-manifest.json"}
    require({item.name for item in path.iterdir()} == names, "Unexpected archive inventory")
    raw = {name: (path / name).read_bytes() for name in names}
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in raw.items()}
    manifest = json.loads(raw["artifact-manifest.json"])
    require(hashes["artifact-manifest.json"] == MANIFEST_SHA
            and manifest == {"algorithm": "sha256", "files": {name: hashes[name] for name in FILES}},
            "Archived file SHA-256 mismatch")
    parsed = {name: [json.loads(line) for line in raw[name].splitlines()] if name.endswith(".jsonl")
              else json.loads(raw[name]) for name in FILES}
    return parsed, hashes


def phc_parameters(phc):
    def decode(text):
        return base64.b64decode(text + "=" * (-len(text) % 4), validate=True)

    empty, variant, version, settings, salt, result = phc.split("$")
    require(not empty and version.startswith("v="), "Invalid PHC header")
    memory, rounds, parallelism = settings.split(",")
    require(memory.startswith("m=") and rounds.startswith("t=") and parallelism.startswith("p="),
            "Invalid PHC settings")
    raw_salt = decode(salt)
    return dict(type=variant, version=int(version[2:]), memory_cost=int(memory[2:]), time_cost=int(rounds[2:]),
                parallelism=int(parallelism[2:]), salt_len=len(raw_salt), hash_len=len(decode(result)),
                encoding="utf-8"), raw_salt.hex()


def verify_context(data):
    conditions = data["conditions.json"]
    identity = dict(session_id=SESSION, sha=SHA, protocol=PROTOCOL, hypothesis_commit=HYPOTHESIS,
                    input_sha256=INPUT_SHA, conditions_sha256=CONDITIONS_SHA)
    require(digest({k: v for k, v in conditions.items() if k != "conditions_sha256"}) == CONDITIONS_SHA,
            "Conditions digest mismatch")
    for record in (conditions, data["status.json"], data["preliminary.json"], data["summary.json"],
                   *data["admission.jsonl"], *data["operations.jsonl"]):
        require(all(record.get(k) == v for k, v in identity.items()), "Session identity mismatch")
    require(conditions["base"] == "ca6cd21a202d1157764fa8aa98099fd2cadb6cd3"
            and conditions["branch"] == "feature/0104-pz04-r5-baseline"
            and conditions["uv_lock_blob"] == "8cd0cff79615ee8b030b764e02bec86f67ee4a8f"
            and conditions["python"] == "3.12.13" and conditions["clock"] == "time.perf_counter_ns"
            and conditions["automatic_thresholds"] == THRESHOLDS, "Historical runtime or protocol mismatch")
    dependencies = dict(conditions["dependencies"])
    require(dependencies["argon2-cffi"] == "25.1.0" and dependencies["argon2-cffi-bindings"] == "26.1.0"
            and dependencies["cffi"] == "2.1.1", "Unexpected library versions")
    command = conditions["command"]
    args = dict(zip(command[4::2], command[5::2], strict=True))
    require(command[1:4] == ["-B", "-m", "experiments.password_verify_r5"]
            and PureWindowsPath(args["--out"]).name == SESSION
            and all(value and args["--" + name.replace("_", "-")] == value
                    for name, value in conditions["manual"].items()), "Command or manual conditions mismatch")

    pinned = json.loads((DOCS / "INPUT-MANIFEST.json").read_bytes())
    raw_input = data["input.json"]
    fixture = raw_input["fixture"]
    require(raw_input == pinned and raw_input["input_sha256"] == digest(fixture) == INPUT_SHA,
            "Input SHA-256 mismatch")
    params, salt = phc_parameters(fixture["phc"])
    require(params == fixture["parameters"] == PARAMETERS and salt == fixture["salt_hex"],
            "PHC parameters or salt mismatch")
    return identity, conditions


def stamp(value):
    timestamp = datetime.fromisoformat(value)
    require(timestamp.utcoffset() is not None, "Missing timestamp timezone")
    return timestamp


def verify_operations(rows):
    calls, warmups, main = [], [], []
    cursor = 0

    def take(tag, expected=True):
        nonlocal cursor
        started, result = rows[cursor:cursor + 2]
        cursor += 2
        require(started["event"] == "call_started" and result["event"] == "call_result"
                and all(started[key] == result[key] == value for key, value in tag.items())
                and result["status"] == "PASS" and result["expected"] is expected
                and result["actual"] is expected, f"Invalid call result: {tag}")
        wall = result["wall_ns"]
        if tag["phase"] == "correctness":
            require(wall is None, f"Correctness call unexpectedly timed: {tag}")
        else:
            require(type(wall) is int and wall > 0, f"Invalid wall clock measurement: {tag}")
        calls.append(dict(tag=tag, start=started["utc"], end=result["utc"]))
        return wall

    for case, expected in EXPECTED_CASES.items():
        take(dict(phase="correctness", case=case), expected)
    for block in range(1, 7):
        values = [take(dict(phase="warmup", block=block, position=n)) for n in range(1, 4)]
        med = median(values)
        previous = warmups[-1]["median_ns"] if warmups else None
        change = abs(med - previous) / previous if previous is not None else None
        stable = change is not None and change <= 0.05
        event = rows[cursor]
        cursor += 1
        require(event["event"] == "warmup_block_result" and event["phase"] == "warmup"
                and event["block"] == block and event["median_ns"] == med
                and event["relative_change"] == change and event["stabilized"] is stable,
                f"Warmup decision mismatch: block {block}")
        warmups.append(dict(block=block, times_ns=values, median_ns=med, relative_change=change, stabilized=stable))
        if stable:
            break
    else:
        raise ValueError("Warmup was not stable before the main series")
    main = [take(dict(phase="main", repeat=i)) for i in range(1, 21)]
    require(cursor == len(rows), "Unexpected operation events")
    return calls, warmups, main


def verify_probe(start, result, tag, check, window):
    require(start["event"] == "probe_started" and result["event"] == "probe_result"
            and start["tag"] == result["tag"] == tag
            and start["check"] == result["checks"] == check and start["sample_seconds"] == window,
            f"Probe identity or window mismatch: {tag}/{check}")
    state = result["state"]
    initial = state["initial_resources"]
    idle1, total1 = state["cpu_raw_start"]
    idle2, total2 = state["cpu_raw_end"]
    idle, total = idle2 - idle1, total2 - total1
    require(total > 0 and 0 <= idle <= total, "Invalid system CPU counters")
    cpu = 100 * (1 - idle / total)
    require(math.isclose(cpu, state["cpu_percent"], rel_tol=0, abs_tol=1e-10)
            and result["status"] == ("READY" if cpu <= THRESHOLDS["cpu_percent_max"] else "CPU_BUSY")
            and result["reasons"] == [], f"CPU reading or outcome mismatch: {tag}/{check}")
    require(0 <= start["elapsed_s"] + window <= result["elapsed_s"] <= THRESHOLDS["wait_limit_s"]
            and window <= state["sample_elapsed_s"] <= result["elapsed_s"]
            and stamp(start["utc"]) <= stamp(initial["utc"]) <= stamp(state["utc"]) <= stamp(result["utc"]),
            f"Invalid probe chronology: {tag}/{check}")
    for reading in (initial, state):
        require(reading["ac_online"] is True and reading["power_scheme"] == THRESHOLDS["power_scheme"]
                and reading["ram_bytes"] >= THRESHOLDS["ram_bytes_min"]
                and reading["free_bytes"] >= THRESHOLDS["free_bytes_min"],
                f"Strict condition failed: {tag}/{check}")
    return cpu, min(initial["ram_bytes"], state["ram_bytes"])


def verify_admission(rows, preliminary, calls):
    pairs = iter(zip(rows[::2], rows[1::2], strict=True))
    counts, retries, ready_cpu = Counter(), [], []
    minimum_ram = math.inf
    previous_end = stamp(rows[0]["utc"])
    for call in (None, *calls):
        tag = {"phase": "preliminary"} if call is None else call["tag"]
        window = THRESHOLDS["preliminary_seconds"] if call is None else THRESHOLDS["call_seconds"]
        busy = []
        check, previous_elapsed = 0, 0
        for start, result in pairs:
            check += 1
            cpu, ram = verify_probe(start, result, tag, check, window)
            require(previous_end <= stamp(start["utc"]) and previous_elapsed <= start["elapsed_s"],
                    f"Probes overlap or elapsed time decreased: {tag}")
            previous_end = stamp(result["utc"])
            previous_elapsed = result["elapsed_s"]
            minimum_ram = min(minimum_ram, ram)
            counts[result["status"]] += 1
            if result["status"] == "READY":
                ready_cpu.append(cpu)
                break
            busy.append(cpu)
        else:
            raise ValueError(f"No successful admission: {tag}")
        if call is None:
            require(all(preliminary[k] == result[k] for k in ("status", "state", "checks", "elapsed_s", "reasons"))
                    and previous_end <= stamp(preliminary["finished_utc"]), "Standalone preliminary mismatch")
            previous_end = stamp(preliminary["finished_utc"])
        else:
            require(previous_end <= stamp(call["start"]) <= stamp(call["end"]), f"Call before READY: {tag}")
            previous_end = stamp(call["end"])
        if busy:
            retries.append(dict(tag=tag, busy_cpu_percent=busy, ready_cpu_percent=cpu, elapsed_s=result["elapsed_s"]))
    require(next(pairs, None) is None, "Extra probes after session")
    return dict(total=sum(counts.values()), counts=dict(counts), retries=retries,
                min_available_ram_bytes=minimum_ram, max_ready_cpu_percent=max(ready_cpu),
                preliminary=dict(status=preliminary["status"], elapsed_s=preliminary["elapsed_s"],
                                 cpu_percent=ready_cpu[0], finished_utc=preliminary["finished_utc"]))


def verify_transcript(archive, conditions):
    """Match the separate shell evidence to the historical session."""
    parent = archive.parent
    manifest = json.loads((parent / "supplemental-manifest.json").read_bytes())
    proof = manifest["transcript"]
    require(manifest["algorithm"] == "sha256" and manifest["session_id"] == SESSION
            and manifest["experiment_sha"] == SHA and manifest["hypothesis_commit"] == HYPOTHESIS
            and proof["file"] == "powershell-transcript.md", "Transcript manifest identity mismatch")
    raw = (parent / proof["file"]).read_bytes()
    require(len(raw) == proof["size_bytes"] and hashlib.sha256(raw).hexdigest() == proof["sha256"],
            "Transcript checksum mismatch")
    lines = raw.decode("utf-8-sig").splitlines()
    prompt = f"PS {conditions['cwd']}> "
    command = conditions["command"]
    args = dict(zip(command[4::2], command[5::2], strict=True))
    require(PureWindowsPath(conditions["cwd"], r".\.venv\Scripts\python.exe") == PureWindowsPath(command[0])
            and prompt + r"$Python = '.\.venv\Scripts\python.exe'" in lines
            and any(line.startswith(f"Python {conditions['python']} ") for line in lines),
            "Transcript interpreter mismatch")
    setup = lines.index(prompt + "git rev-parse HEAD")
    invocation = lines.index(prompt + "& $Python -B -m experiments.password_verify_r5 --out $Run "
                             "--windows-power-mode $PowerMode --laptop-position $Position --cooling $Cooling")
    exit_line = lines.index(prompt + "$LASTEXITCODE")
    run_line = lines.index(prompt + "$Run")
    require(setup < invocation < exit_line < run_line and lines[setup + 1] == SHA
            and lines[invocation + 1] == f"COMPLETED: {args['--out']}"
            and lines[run_line + 1] == args["--out"], "Transcript command or chronology mismatch")
    exit_code = int(lines[exit_line + 1])
    require(exit_code == proof["shell_exit_code"] == 0, "Transcript exit code mismatch")
    for label, key in (("Подрежим питания Windows", "windows_power_mode"),
                       ("Положение ноутбука", "laptop_position"), ("Условия охлаждения", "cooling")):
        require(f"{label}: {conditions['manual'][key]}" in lines[:invocation],
                "Transcript manual conditions mismatch")
    for item in archive.iterdir():
        recorded = str(PureWindowsPath(args["--out"], item.name))
        regex = re.compile(re.escape(recorded) + r"\s+" + str(item.stat().st_size))
        require(any(regex.fullmatch(line.strip()) for line in lines[run_line + 2:]),
                f"Transcript file length mismatch: {item.name}")
    return {"file": "evidence/" + proof["file"], "sha256": proof["sha256"], "shell_exit_code": exit_code}

def verify(path=ARCHIVE):
    data, hashes = read_archive(path)
    identity, conditions = verify_context(data)
    operations, admissions = data["operations.jsonl"], data["admission.jsonl"]
    completion = data["status.json"]
    require(completion["status"] == "COMPLETED", "Archived session did not complete")
    for rows in (operations, admissions):
        require(all(stamp(a["utc"]) <= stamp(b["utc"]) for a, b in pairwise(rows))
                and stamp(rows[-1]["utc"]) <= stamp(completion["finished_utc"]), "Invalid session chronology")
    calls, warmups, main = verify_operations(operations)
    admission = verify_admission(admissions, data["preliminary.json"], calls)
    summary = dict(main_calls=len(main), warmup_blocks=len(warmups),
                   warmup_medians_ns=[block["median_ns"] for block in warmups],
                   min_ns=min(main), median_ns=median(main), max_ns=max(main),
                   relative_range_percent=100 * (max(main) - min(main)) / median(main))
    require(data["summary.json"] == {**identity, **summary}, "Archived statistics do not match raw times")
    return dict(verification="PASS", **identity, artifacts_sha256=hashes, status=completion["status"],
                shell_transcript=verify_transcript(path, conditions), completed_utc=completion["finished_utc"],
                conditions={key: conditions[key] for key in ("python", "os", "hardware", "manual", "uv_lock_blob")},
                parameters=PARAMETERS, operation_events=len(operations), successful_calls=len(calls),
                functional_pass=len(EXPECTED_CASES), warmup=warmups, main_times_ns=main, summary=summary,
                admission=admission, r6_threshold_factor=1.5, r6_reference_ms=summary["median_ns"] * 1.5 / 1e6)


def render(result, view):
    if view == "json":
        return json.dumps(result, indent=2, ensure_ascii=False, sort_keys=True)
    env, admission, params = (result[k] for k in ("conditions", "admission", "parameters"))
    pre = admission["preliminary"]
    cpu = env["hardware"]["cpu"][0]
    lines = [
        "READ-ONLY: сохранённая базовая линия p=4",
        f"SHA эксперимента: {result['sha']}",
        f"Сессия: {result['session_id']} | {result['status']}",
        f"{result['protocol']} | CPython {env['python']} | {env['os']}",
        f"Argon2id v={params['version']} | m={params['memory_cost']} КиБ | t={params['time_cost']} | p={params['parallelism']}",
    ]
    if view == "conditions":
        manual = env["manual"]
        lines += [
            "Запуск серии: python -B -m experiments.password_verify_r5 --out <каталог сессии>",
            f"{cpu['Name']} | {cpu['NumberOfCores']} ядер / {cpu['NumberOfLogicalProcessors']} логических",
            f"AC / Balanced | RAM всего {env['hardware']['total_ram_bytes'] / 1024**3:.2f} ГиБ",
            f"Вручную: {manual['windows_power_mode']} | {manual['laptop_position']}",
            manual["cooling"],
            f"Предварительный допуск {pre['status']}: {pre['elapsed_s']:.3f} с, CPU {pre['cpu_percent']:.4f}%",
            f"Функциональные проверки: {result['functional_pass']}/5 PASS | вызовов всего {result['successful_calls']}",
        ]
        for row in result["warmup"]:
            times = " ".join(str(value) for value in row["times_ns"])
            change = "—" if row["relative_change"] is None else f"{100 * row['relative_change']:.4f}%"
            lines.append(f"Прогрев {row['block']}: {times} нс | медиана {row['median_ns']} | Δ {change}")
        lines.append("Стабилизация: |Mпосл − Mпред| / Mпред ≤ 5%; завершена на третьем блоке.")
    else:
        counts = admission["counts"]
        worst = max(admission["retries"], key=lambda row: row["elapsed_s"])
        lines += [
            f"Допуск: {admission['total']} проб, {counts['READY']} READY, {counts['CPU_BUSY']} CPU_BUSY",
            f"Максимальный допуск: №{worst['tag']['repeat']}, {worst['elapsed_s']:.3f} с | ожидание вне таймера",
            "Основные измерения в порядке выполнения, нс:",
        ]
        for i in range(0, len(result["main_times_ns"]), 5):
            times = "  ".join(str(value) for value in result["main_times_ns"][i:i + 5])
            lines.append(f"{i + 1:02d}–{i + 5:02d}  {times}")
        stats = result["summary"]
        lines += [
            f"min {stats['min_ns'] / 1e6:.4f} | median {stats['median_ns'] / 1e6:.4f} "
            f"| max {stats['max_ns'] / 1e6:.4f} мс | размах {stats['relative_range_percent']:.4f}%",
            f"Ориентир Р6: {stats['median_ns'] / 1e6:.4f} × {result['r6_threshold_factor']} "
            f"= {result['r6_reference_ms']:.5f} мс (расчёт)",
        ]
    lines.append(f"VERIFY PASS: {len(result['artifacts_sha256'])} файлов | SHA-256 | PHC | условия | допуск | времена")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, default=ARCHIVE)
    parser.add_argument("--view", choices=("conditions", "series", "json"), required=True)
    args = parser.parse_args()
    try:
        print(render(verify(args.evidence), args.view))
    except (OSError, ValueError, TypeError, KeyError, IndexError) as error:
        print(f"VERIFY FAIL: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
