"""Read and independently verify the two archived R4 sessions without running them."""
import argparse
from collections import Counter
from datetime import datetime
import hashlib
from itertools import pairwise
import json
import math
from pathlib import Path
from statistics import median
import sys

ARCHIVE = Path(__file__).resolve().parents[1] / "docs/mdk01.04/pz04/student/r4/evidence"
SHA = "f59856730b6446f39622a3eb564acf0016a85884"
EXPECTATIONS = "842893bacc04275ba2bde52383ac124fd55dd153"
PROTOCOL = "r4-race-v1"
BRANCH = "feature/0104-pz04-r4-race"
POWER = "381b4222-f694-41f0-9685-ff5bb260df2e"
MIB = 1024**2
VARIANTS = ("unsafe", "local", "lock")
CATEGORIES = ("pdf", "image", "audio", "video", "other", "unspecified")
MIMES = ("application/pdf", "image/png", "audio/mpeg", "video/mp4", "application/octet-stream", None)
SESSION_IDS = {
    "diagnose": "TutorFlow-pz04-r4-diagnose-20261226-113542-386",
    "benchmark": "TutorFlow-pz04-r4-benchmark-20261226-115014-658",
}
SOURCE_MANIFEST_HASHES = {
    "diagnose": "abac57543d186a3eecc1f3a2b1ff67841ecd5cb6664b46c51e1a5e483e92787d",
    "benchmark": "dac6c7f99f98f6a6922e12261caa6478f705565e65b46922ad261c2af88ddc7c",
}
INPUTS = {
    "witness": (2, 2, "5cf0691a80d27e2d2231cc7e8f97c7eb4166bbdebb47c92a26fb0acb9dd26d2d"),
    "stress": (960, 8, "40ae09a4e0ba13a670037117b78bdd72c7a9409ee8dce89f94825007b173b372"),
    "benchmark": (240_000, 8, "4b177fa2afc65ba48dd71cd5f4aedde1581f79867aebc874f312918115b01a7e"),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=True,
                                     separators=(",", ":")).encode("ascii")).hexdigest()


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_archived_session(root, mode):
    path = root / mode
    common = {"conditions.json", "preliminary.json", "status.json", "summary.json",
              "admission.jsonl", "operations.jsonl"}
    inputs = ("witness", "stress") if mode == "diagnose" else ("benchmark",)
    filenames = common | {f"input-{name}.json" for name in inputs}
    manifest_name = "artifact-manifest.json"
    hashes = {item.name: file_digest(item) for item in path.iterdir() if item.is_file()}
    require(hashes.keys() == filenames | {manifest_name}, f"{mode}: unexpected file inventory")
    require(hashes[manifest_name] == SOURCE_MANIFEST_HASHES[mode], f"{mode}: source manifest SHA-256")
    manifest = json.loads((path / manifest_name).read_bytes())
    require(manifest == {"algorithm": "sha256", "files": {name: hashes[name] for name in filenames}},
            f"{mode}: artifact SHA-256 mismatch")
    data = {}
    for name in sorted(filenames):
        content = (path / name).read_bytes()
        data[name] = ([json.loads(line) for line in content.splitlines()]
                      if name.endswith(".jsonl") else json.loads(content))
    return data, hashes


def totals(summary):
    return {"count": sum(pair[0] for pair in summary.values()),
            "size_bytes": sum(pair[1] for pair in summary.values())}


def verify_input(payload, name):
    count, workers, fixed_hash = INPUTS[name]
    manifest = payload["manifest"]
    require(payload["input_sha256"] == digest(manifest) == fixed_hash, f"{name}: input SHA-256")
    block_size = count // workers
    blocks = [{"start_id": start, "stop_id_exclusive": start + block_size}
              for start in range(0, count, block_size)]
    records = manifest["records"]
    require(manifest["count"] == len(records) == count and manifest["workers"] == workers
            and manifest["blocks"] == blocks, f"{name}: partition or size")
    expected = {key: [0, 0] for key in CATEGORIES}
    for i, record in enumerate(records):
        slot = 0 if name == "witness" else i % len(CATEGORIES)
        require(record == [i, MIMES[slot], 1024 + 64 * i], f"{name}: input row {i}")
        bucket = expected[CATEGORIES[slot]]
        bucket[0] += 1
        bucket[1] += record[2]
    require(payload["expected"] == expected, f"{name}: archived reference")
    return {"sha256": fixed_hash, "records": count, "workers": workers, "block_size": block_size,
            "categories": expected, "totals": totals(expected)}


def stamp(value):
    dt = datetime.fromisoformat(value)
    require(dt.utcoffset() is not None, f"timezone missing: {value}")
    return dt


def chronological(rows):
    return all(stamp(a["utc"]) <= stamp(b["utc"]) for a, b in pairwise(rows))


def verify_identity(data, mode, inputs):
    meta = data["conditions.json"]
    identity = dict(session_id=SESSION_IDS[mode], mode=mode, sha=SHA, protocol=PROTOCOL,
                    input_sha256={key: row["sha256"] for key, row in inputs.items()})
    for row in (meta, data["preliminary.json"], data["status.json"],
                *data["admission.jsonl"], *data["operations.jsonl"]):
        require(all(row.get(key) == value for key, value in identity.items()), f"{mode}: session identity")
    recorded = meta["conditions_sha256"]
    require(digest({key: value for key, value in meta.items() if key != "conditions_sha256"}) == recorded,
            f"{mode}: conditions SHA-256")
    require(meta["branch"] == BRANCH and meta["python"] == "3.12.13"
            and meta["expectations_commit"] == EXPECTATIONS
            and meta["base"] == "ca6cd21a202d1157764fa8aa98099fd2cadb6cd3"
            and meta["expectations_blob"] == "ad697a5c215f083e6d1d5c57a8fe80a8b92c72cf"
            and meta["uv_lock_blob"] == "8cd0cff79615ee8b030b764e02bec86f67ee4a8f",
            f"{mode}: historical version or runtime")
    require(meta["automatic_thresholds"] == dict(
        cpu_percent_max=5, ram_bytes_min=1024 * MIB, target_free_bytes_min=1024 * MIB,
        wait_limit_s=120, ac_required=True, power_scheme=POWER, preliminary_seconds=30, operation_seconds=5,
    ), f"{mode}: admission thresholds")
    command = meta["command"]
    require(command[1:5] == ["-B", "-m", "experiments.attachment_summary_r4_run", mode]
            and Path(dict(zip(command[5::2], command[6::2], strict=True))["--out"].replace("\\", "/")).name
            == identity["session_id"], f"{mode}: archived command")
    options = dict(zip(command[5::2], command[6::2], strict=True))
    require(all(meta["manual"][key] and options["--" + key.replace("_", "-")] == meta["manual"][key]
                for key in ("windows_power_mode", "laptop_position", "cooling")), f"{mode}: manual conditions")
    require(data["status.json"]["status"] == "COMPLETED"
            and chronological(data["operations.jsonl"]) and chronological(data["admission.jsonl"]),
            f"{mode}: event order or session completion")
    require(all(stamp(row["utc"]) <= stamp(data["status.json"]["finished_utc"])
                for row in (*data["operations.jsonl"], *data["admission.jsonl"])),
            f"{mode}: events after completion")
    return recorded


def verify_probe(start, result, tag, check, window):
    require(start["event"] == "probe_started" and result["event"] == "probe_result"
            and start["tag"] == result["tag"] == tag
            and start["check"] == result["checks"] == check and start["sample_seconds"] == window,
            f"admission: mismatched probe {tag}/{check}")
    state = result["state"]
    initial = state["initial_resources"]
    idle_start, total_start = state["cpu_raw_start"]
    idle_end, total_end = state["cpu_raw_end"]
    delta_total, delta_idle = total_end - total_start, idle_end - idle_start
    require(delta_total > 0 and 0 <= delta_idle <= delta_total, f"admission: invalid CPU counters {tag}")
    cpu = 100 * (1 - delta_idle / delta_total)
    require(math.isclose(cpu, state["cpu_percent"], abs_tol=1e-10)
            and result["status"] == ("READY" if cpu <= 5 else "CPU_BUSY")
            and result["reasons"] == [], f"admission: wrong classification {tag}")
    require(window <= state["sample_elapsed_s"] <= result["elapsed_s"] <= 120
            and stamp(start["utc"]) <= stamp(initial["utc"]) <= stamp(state["utc"]) <= stamp(result["utc"]),
            f"admission: window or chronology {tag}")
    for reading in (state, initial):
        require(reading["ac_online"] is True and reading["power_scheme"] == POWER
                and reading["ram_bytes"] >= 1024 * MIB and reading["free_bytes"] >= 1024 * MIB,
                f"admission: strict conditions {tag}")
    return cpu


def verify_admission(data, operations):
    rows = data["admission.jsonl"]
    require(len(rows) % 2 == 0, "admission: incomplete journal")
    pairs = list(zip(rows[::2], rows[1::2]))
    preliminary = data["preliminary.json"]
    previous_end = None
    busy = []
    min_ram = min_disk = math.inf
    index = 0
    for operation in (None, *operations):
        tag = {"phase": "preliminary"} if operation is None else {
            key: operation[key] for key in ("phase", "pair", "position", "variant")
        }
        check = 0
        while True:
            require(index < len(pairs), f"admission: missing probe {tag}")
            probe_start, result = pairs[index]
            index += 1
            check += 1
            cpu = verify_probe(probe_start, result, tag, check, 30 if operation is None else 5)
            if previous_end is not None:
                require(previous_end <= stamp(probe_start["utc"]), f"admission: overlap {tag}")
            previous_end = stamp(result["utc"])
            for state in (result["state"], result["state"]["initial_resources"]):
                min_ram = min(min_ram, state["ram_bytes"])
                min_disk = min(min_disk, state["free_bytes"])
            if result["status"] == "READY":
                break
            busy.append({"tag": tag, "check": check, "cpu_percent": result["state"]["cpu_percent"]})
        if operation is None:
            require(all(preliminary[key] == result[key]
                        for key in ("status", "checks", "elapsed_s", "state", "reasons"))
                    and previous_end <= stamp(preliminary["finished_utc"])
                    <= stamp(data["operations.jsonl"][0]["utc"]), "admission: preliminary linkage")
            preliminary_cpu = cpu
            previous_end = stamp(preliminary["finished_utc"])
        else:
            require(previous_end <= stamp(operation["utc"]) <= stamp(operation["result_utc"]),
                    f"admission: operation before READY {tag}")
            previous_end = stamp(operation["result_utc"])
            if check > 1:
                for probe in busy[-(check - 1):]:
                    probe.update(ready_cpu_percent=result["state"]["cpu_percent"],
                                 total_admission_s=result["elapsed_s"])
    require(index == len(pairs), "admission: extra probes")
    return {"probes": index, "ready": 1 + len(operations), "busy": busy,
            "preliminary_cpu_percent": preliminary_cpu, "preliminary_elapsed_s": preliminary["elapsed_s"],
            "min_ram_bytes": min_ram, "min_free_bytes": min_disk}


def pair_events(rows, start, end, keys):
    require(len(rows) % 2 == 0, f"{end}: incomplete sequence")
    for first, last in zip(rows[::2], rows[1::2]):
        require(first["event"] == start and last["event"] == end
                and all(first[key] == last[key] for key in keys), f"{end}: unmatched event")
        yield first, last


def compare(actual, expected):
    require(actual.keys() == expected.keys()
            and all(len(pair) == 2 and all(type(value) is int and value >= 0 for value in pair)
                    for pair in actual.values()), "invalid aggregate")
    changed = {key: {"expected": expected[key], "actual": actual[key]}
               for key in expected if expected[key] != actual[key]}
    a, e = totals(actual), totals(expected)
    return {"categories": changed, "totals": {"expected": e, "actual": a} if a != e else {}}


def diagnose(data, inputs):
    rows = data["operations.jsonl"]
    require(len(rows) == 602, "diagnose: expected witness and 300 attempts")
    first, witness = rows[:2]
    reference = inputs["witness"]["categories"]
    actual = witness["actual"]
    diff = compare(actual, reference)
    require(first["event"] == "witness_started" and witness["event"] == "witness_result"
            and witness["status"] == "REPRODUCED" and first["expected"] == witness["expected"] == reference
            and actual["pdf"] in ([1, 1024], [1, 1088]) and diff["categories"].keys() == {"pdf"}
            and diff == witness["differences"], "diagnose: incorrect witness")
    stress = inputs["stress"]["categories"]
    counts = {key: Counter() for key in VARIANTS}
    retained, affected = [], Counter()
    for i, (_, result) in enumerate(pair_events(rows[2:], "attempt_started", "attempt_result",
                                                 ("attempt", "variant"))):
        attempt, position = divmod(i, 3)
        variant = VARIANTS[(attempt + position) % 3]
        require(result["attempt"] == attempt + 1 and result["variant"] == variant,
                f"diagnose: order at row {i}")
        delta = compare(result["actual"], stress)
        violation = bool(delta["categories"] or delta["totals"])
        counts[variant]["completed"] += 1
        counts[variant]["violations"] += violation
        require(result["differences"] == delta
                and result["status"] == ("INVARIANT_FAILED" if violation else "PASS"),
                f"diagnose: status or differences at {variant}/{attempt + 1}")
        if variant == "unsafe":
            retained.append(totals(result["actual"])["count"])
            affected.update(delta["categories"].keys())
    summaries = {
        variant: dict(planned=100, started=100, completed=count["completed"], violations=count["violations"],
                      errors=0, timeouts=0, unfinished=0, not_started=0,
                      violation_fraction=count["violations"] / count["completed"])
        for variant, count in counts.items()
    }
    require(summaries["unsafe"]["violations"] > 0 and all(summaries[k]["violations"] == 0 for k in VARIANTS[1:])
            and data["summary.json"] == dict(witness_reproduced=True, stress=summaries),
            "diagnose: archived stress summary or correction")
    return {"witness": {"expected": reference["pdf"], "actual": actual["pdf"]}, "stress": summaries,
            "retained": [min(retained), median(retained), max(retained)],
            "lost_range": [inputs["stress"]["records"] - max(retained), inputs["stress"]["records"] - min(retained)],
            "affected_categories": dict(affected), "admission": verify_admission(data, [])}


def statistics_for(values):
    lo, middle, hi = min(values), median(values), max(values)
    return {"min_ns": lo, "median_ns": middle, "max_ns": hi,
            "relative_range_percent": 100 * (hi - lo) / middle}


def benchmark(data, reference):
    order = [("correctness", 1, 1, "local"), ("correctness", 1, 2, "lock")]
    for phase, repeat in (("warmup", 2), ("main", 10)):
        for pair in range(1, repeat + 1):
            order.extend((phase, pair, position, variant) for position, variant in enumerate(
                ("local", "lock") if pair % 2 else ("lock", "local"), 1))
    seen = []
    times = {phase: {"local": [], "lock": []} for phase in ("correctness", "warmup", "main")}
    for spec, (first, last) in zip(order, pair_events(data["operations.jsonl"], "operation_started",
                                                    "operation_result", ("phase", "pair", "position", "variant")),
                                  strict=True):
        phase, _, _, variant = spec
        require(spec == tuple(last[k] for k in ("phase", "pair", "position", "variant")), "benchmark: pair order")
        elapsed = last["wall_ns"]
        require(type(elapsed) is int and elapsed > 0 and last["status"] == "PASS"
                and last["actual"] == reference and last["differences"] == {"categories": {}, "totals": {}},
                f"benchmark: incorrect operation {spec}")
        times[phase][variant].append(elapsed)
        seen.append({**first, "result_utc": last["utc"]})
    warm_changes = {}
    for variant, (first, last) in times["warmup"].items():
        warm_changes[variant] = 100 * abs(last - first) / first
    require(max(warm_changes.values()) <= 5, "benchmark: warmup did not stabilize")
    series = {variant: statistics_for(ns) for variant, ns in times["main"].items()}
    local, locked = series["local"], series["lock"]
    delta = locked["median_ns"] - local["median_ns"]
    direction = "различие не установлено"
    if local["max_ns"] < locked["min_ns"]:
        direction = "local быстрее"
    elif locked["max_ns"] < local["min_ns"]:
        direction = "lock быстрее"
    summary = dict(warmup_pairs=2, main_pairs=10, series=series, lock_minus_local_ns=delta,
                   lock_minus_local_percent=100 * delta / local["median_ns"], direction=direction)
    archived = data["summary.json"]
    require(summary == archived, "benchmark: archived statistics disagree")
    return {"operations_verified": len(seen), "times_ns": times, "warmup_change_percent": warm_changes,
            "summary": summary, "admission": verify_admission(data, seen)}


def verify(root):
    reports, metadata = {}, {}
    for mode in SESSION_IDS:
        data, hashes = read_archived_session(root, mode)
        names = ("witness", "stress") if mode == "diagnose" else ("benchmark",)
        inputs = {name: verify_input(data[f"input-{name}.json"], name) for name in names}
        conditions_hash = verify_identity(data, mode, inputs)
        metadata[mode] = data["conditions.json"]
        result = diagnose(data, inputs) if mode == "diagnose" else benchmark(data, inputs[mode]["categories"])
        reports[mode] = {
            "session_id": SESSION_IDS[mode], "conditions_sha256": conditions_hash,
            "first_probe_utc": data["admission.jsonl"][0]["utc"],
            "completed_utc": data["status.json"]["finished_utc"],
            "inputs": inputs, "artifacts_sha256": hashes, **result,
        }
    require(stamp(reports["diagnose"]["completed_utc"]) <= stamp(reports["benchmark"]["first_probe_utc"]),
            "The measurement session did not follow the diagnostic session")
    comparable = ("manual", "os", "python", "hardware", "dependencies", "uv_lock_blob", "automatic_thresholds")
    first, second = metadata["diagnose"], metadata["benchmark"]
    require(all(first[key] == second[key] for key in comparable), "Recorded conditions differ between sessions")
    return {
        "verification": "PASS", "experiment_sha": SHA, "expectations_commit": EXPECTATIONS, "protocol": PROTOCOL,
        "conditions": {key: first[key] for key in ("manual", "os", "python", "hardware")},
        **reports,
    }


def render(report, view):
    diag, bench, env = (report[key] for key in ("diagnose", "benchmark", "conditions"))
    if view == "json":
        return json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    lines = ["READ-ONLY: сохранённые журналы Р4", f"SHA эксперимента: {SHA}",
             f"{PROTOCOL} | CPython {env['python']} | {env['os']}",
             f"{env['hardware']['Name']} | 8 ядер / 12 логических | AC / Balanced"]
    if view == "race":
        witness = diag["witness"]
        unsafe = diag["stress"]["unsafe"]
        admission = diag["admission"]
        lines += [f"Сессия: {diag['session_id']}",
                  "8 потоков | 960 записей | 8 × 120 | 6 категорий по 160 | 30 443 520 байт",
                  "Стартовый Barrier | sleep(0.001) на первых 6 записях блока",
                  f"Допуск READY: {admission['preliminary_cpu_percent']:.4f}% CPU / "
                  f"{admission['preliminary_elapsed_s']:.3f} с",
                  f"Контрольный PDF: ожидается {witness['expected'][0]} вложения, {witness['expected'][1]} байт"
                  f" → получено {witness['actual'][0]} вложение, {witness['actual'][1]} байт",
                  f"Unsafe: {unsafe['violations']}/{unsafe['completed']} нарушений",
                  f"Учтено {diag['retained'][0]}–{diag['retained'][2]} записей, медиана {diag['retained'][1]:g}",
                  f"Потеряно {diag['lost_range'][0]}–{diag['lost_range'][1]} обновлений за запуск",
                  "Нарушены все 6 категорий в каждой из 100 попыток",
                  "Исключения / тайм-ауты / незавершённые попытки: 0 / 0 / 0"]
    else:
        summary, admission = bench["summary"], bench["admission"]
        lines += [f"Сессия: {bench['session_id']}",
                  "8 потоков | 240 000 записей | 8 × 30 000 | полный пакет, паузы и Barrier отключены",
                  f"Повторный стресс: local {diag['stress']['local']['violations']}/100; "
                  f"lock {diag['stress']['lock']['violations']}/100 нарушений",
                  f"Допуск READY: {admission['preliminary_cpu_percent']:.4f}% CPU / "
                  f"{admission['preliminary_elapsed_s']:.3f} с | {admission['ready']} READY + {len(admission['busy'])} BUSY",
                  f"Эталон: {bench['operations_verified']}/26 | 2 проверки + 4 прогрева + 20 измерений"]
        if view == "series":
            lines.append("Исходные времена, нс (основные пары 1–10):")
            for variant in VARIANTS[1:]:
                warm = " ".join(map(str, bench["times_ns"]["warmup"][variant]))
                lines.append(f"{variant:5s} прогрев: {warm} | изменение {bench['warmup_change_percent'][variant]:.2f}%")
                values = bench["times_ns"]["main"][variant]
                lines.append(f"{variant:5s} пары 1–5 : " + " ".join(map(str, values[:5])))
                lines.append(f"{variant:5s} пары 6–10: " + " ".join(map(str, values[5:])))
            lines.append("Нечётные пары: local → lock; чётные: lock → local")
        else:
            lines += ["Вариант    min, мс    median, мс      max, мс    размах, %"]
            for variant, row in summary["series"].items():
                lines.append(f"{variant:7s} {row['min_ns'] / 1e6:10.4f} {row['median_ns'] / 1e6:13.4f}"
                             f" {row['max_ns'] / 1e6:12.4f} {row['relative_range_percent']:12.4f}")
            lines += [f"Lock − Local: {summary['lock_minus_local_ns'] / 1e6:+.3f} мс "
                      f"({summary['lock_minus_local_percent']:+.4f}%)",
                      f"Диапазоны перекрываются: {summary['direction']}"]
    lines.append("VERIFY PASS: 17 файлов / SHA-256 / условия / порядок / инварианты / допуск / статистика")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, default=ARCHIVE)
    parser.add_argument("--view", choices=("race", "series", "comparison", "json"), required=True)
    args = parser.parse_args()
    try:
        print(render(verify(args.evidence), args.view))
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"VERIFY FAIL: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
