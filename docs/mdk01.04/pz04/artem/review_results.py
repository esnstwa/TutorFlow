"""Check the repeat criteria and keep the original and revised evidence comparable."""
import argparse
import csv
import hashlib
from pathlib import Path
from statistics import median

from execution import PROTOCOL, write
from report_data import (
    RANGE,
    figures,
    page,
    read,
    spread,
    summarize,
    table,
    undetermined,
)
from warmup import MEASURED, warmed, warmed_io

REPEATED = {
    "calendar-cpu": ("p", "block", (0, 1, 2, 4, 8, 12), "calendar-cpu-input"),
    "grading-cpu": ("p", "block", (0, 2), "grading-cpu-input"),
    "calendar-io": ("mode", "block", (1, 2, 4, 8), "scaled-input"),
    "calendar-ab-pz02": ("mode", "block", ("A", "B"), "original-input"),
    "calendar-cost": ("mode", "index", ("lock", "merge"), "calendar-race-input"),
    "grading-cost": ("mode", "index", ("lock", "merge"), "grading-race-input"),
    "celery": ("replicas", "block", (1, 2), "celery-input"),
}


def checksum(folder, label):
    path = folder / f"{label}.json"
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def duration(series, row):
    if series == "calendar-ab-pz02":
        return median(call["end_ns"] - call["start_ns"] for call in row["calls"])
    return row.get("wall_ns", row.get("elapsed_ns"))


def evidence(original, retest, label, spec):
    field, block, modes, source = spec
    new = read(retest, label)
    assert new["protocol"] == PROTOCOL
    assert {row[field] for row in new["rows"]} == set(modes)
    source_folder = original if label.endswith("-cost") else retest
    if label == "calendar-cpu" and not (retest / f"{source}.json").exists():
        # The study tree stores the identical 131072-row fixture once in data/.
        assert (retest / f"{source}.sha256").read_text().split()[0] == new["source_sha256"]
        source_folder = original
    assert checksum(source_folder, source) == new["source_sha256"]
    assert checksum(original, source) == new["source_sha256"]
    if label == "celery":
        assert all(r["complete"] and r["correct"] == 24 and r["one_submission_per_recipient"]
                   and len(r["attempts"]) == 24
                   and all(a["equivalent"] for a in r["attempts"].values()) for r in new["rows"])
    if label.endswith("-cpu"):
        old = read(original, label)
        assert old["result_sha256"] == new["result_sha256"]
    result = []
    for mode in modes:
        rows = [r for r in new["rows"] if r[field] == mode]
        warm = [duration(label, r)/1e6 for r in rows if r["warmup"]]
        samples = [duration(label, r)/1e6 for r in rows if not r["warmup"]]
        ready = warmed_io(warm) if new.get("infrastructure_warmup") else warmed(warm, new.get("minimum_warmup_drop", 0.0))
        assert ready and len(samples) == MEASURED
        assert max(r[block] for r in rows if r["warmup"]) + 1 == min(r[block] for r in rows if not r["warmup"])
        assert all(r.get("equivalent", True) for r in rows)
        result.append({"mode": mode, "warm_ms": warm, "sample_ms": samples,
                       "median_change_pct": 100*(median(samples)/median(warm[-3:])-1),
                       **spread(samples)})
    count = len(result[0]["warm_ms"])
    for mode in modes:
        assert [r[block] for r in new["rows"] if r[field] == mode] == list(range(count + MEASURED))
    assert count <= (16 if new.get("infrastructure_warmup") else 12)
    print(f"{label}: input verified, {len(result[0]['warm_ms'])} warmup + {MEASURED} measured blocks")
    return result


def export(original, retest, rendered):
    rendered.mkdir(exist_ok=True, parents=True)
    stats = summarize(original)
    new = summarize(retest)
    checked = {}
    for label, spec in REPEATED.items():
        if not (retest / f"{label}.json").exists():
            raise FileNotFoundError(label)
        if label == "celery" and not new[label]:
            rows = read(retest, label)["rows"]
            assert rows and all(row["warmup"] and row["complete"] for row in rows)
            assert checksum(original, "celery-input") == checksum(retest, "celery-input")
            stats.pop(label)
            diagnostic = []
            for mode in (1, 2):
                group = [row for row in rows if row["replicas"] == mode]
                values = [row["wall_ns"]/1e9 for row in group]
                diagnostic.append(dict(replicas=mode, warm_s=values, blocks=len(values),
                    valid=sum(row["correct"] for row in group),
                    extra=sum(a["runs"]-1 for row in group for a in row["attempts"].values()),
                    **spread(values)))
            for end in range(6, min(t["blocks"] for t in diagnostic)+1):
                assert not all(warmed_io(t["warm_s"][:end]) for t in diagnostic)
            write(retest / "celery-warmup-only.json", diagnostic)
            assert not (rendered / "celery.csv").exists(), "Use a fresh destination"
            print("Celery: warmup only, no comparison")
            continue
        checked[label] = evidence(original, retest, label, spec)
        if label.endswith("-cost"):
            key = label.split("-")[0] + "-race"
            for row, update in zip(stats[key][1:], checked[label], strict=True):
                row.update({name: update[name] for name, _ in RANGE})
        else:
            stats[label] = new[label]
    write(retest / "warmup-checks.json", checked)
    write(rendered / "summary.json", stats)
    for label, rows in stats.items():
        columns = list(dict.fromkeys(k for row in rows for k in row))
        with (rendered / f"{label}.csv").open("w", newline="", encoding="utf-8-sig") as file:
            csv_writer = csv.DictWriter(file, fieldnames=columns)
            csv_writer.writeheader()
            csv_writer.writerows(rows)

    figures(rendered, stats, original)
    if "celery" not in stats:
        (rendered / "views/celery.html").write_text(page(
            "Celery · прерванный прогрев",
            "Диагностика, 24 работы на запуск. Нет общего допуска. Зачётных блоков нет.",
            table(diagnostic, [("replicas","Реплик"), ("blocks","Прогревов"), ("min","Мин., с"),
                 ("max","Макс., с"), ("valid","Корректных работ"), ("extra","Доп. запусков")])),
            encoding="utf-8")
    descriptions = {
        "02": ("calendar-cpu", "Рисунок 2 · Процессорное масштабирование",
               "12 логических CPU, 131 072 записи, 5 замеров. Полное время включает пул и передачу.",
               [("p", "p"), *RANGE, ("speedup", "S"), ("efficiency", "E"), ("amdahl_fraction", "f")]),
        "03": ("calendar-io", "Рисунок 3 · Чтение из PostgreSQL",
               "32 чтения, 8 преподавателей, отдельная Session, пул 8, тёплый кэш, 5 замеров.",
               [("executors", "k"), *RANGE, ("q", "Чтений/с")]),
        "05": ("calendar-cost", "Рисунок 5 · Синхронизация и стоимость",
               "Те же проверки инварианта и новый ряд стоимости без искусственной паузы. Пять замеров.",
               [("mode", "Режим"), ("runs", "Проверок"), ("violations", "Нарушений"), *RANGE]),
        "06": ("calendar-ab-pz02", "Рисунок 6 · Базовая линия ПЗ №2",
               "SQLite в памяти, 32 чтения на блок, медианы полных вызовов. Пять замеров.",
               [("mode", "Вариант"), ("sql", "SQL/вызов"), *RANGE, ("series", "Медианы серий, мс")]),
        "celery": ("celery", "Повтор серии Celery",
               "Два процесса на реплику, четыре слота gVisor, 24 работы на серию, 5 замеров.",
               [("executors", "Реплик"), *RANGE, ("q", "Работ/с"), ("p95", "p95, с"), ("extra_runs", "Повторных запусков")]),
        "grading-cpu": ("grading-cpu", "Контроль CPU проверки Python",
               "Повторена только пара последовательный режим / два процесса. Пять замеров.",
               [("p", "p"), *RANGE, ("speedup", "S"), ("efficiency", "E")]),
    }
    for key, (label, title, caption, cols) in descriptions.items():
        if label not in checked:
            continue
        if key == "05":
            rows = stats["calendar-race"][1:]
        else:
            rows = stats[label][:1] if key == "06" else stats[label]
        caption += f" Прогрев стабилизирован после {len(checked[label][0]['warm_ms'])} блоков."
        (rendered / "views" / f"{key}.html").write_text(page(title, caption, table(rows, cols)), encoding="utf-8")
    if "celery" in checked:
        one, two = stats["celery"]
        print("Celery Q change:", 100*(two["q"]/one["q"]-1),
              "p95 change:", 100*(two["p95"]/one["p95"]-1),
              "overlap/no clear difference:", undetermined(one["q_span"], two["q_span"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("original", type=Path)
    parser.add_argument("retest", type=Path)
    parser.add_argument("rendered", type=Path)
    args = parser.parse_args()
    export(args.original, args.retest, args.rendered)
