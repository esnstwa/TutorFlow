"""Calculate tables from source series and render seven evidence views."""
import argparse
import csv
import inspect
import json
from html import escape
from pathlib import Path
from statistics import median

import execution
from execution import PROTOCOL, write


def read(folder, name):
    return json.loads((folder / f"{name}.json").read_text(encoding="utf-8-sig"))


def spread(values):
    lowest, middle, highest = min(values), median(values), max(values)
    return {"min": lowest, "median": middle, "max": highest, "span": highest-lowest,
                "relative_span": (highest-lowest)/middle if middle else None}


def undetermined(a, b):
    return (a["min"] <= b["max"] and b["min"] <= a["max"]
            and abs(a["median"]-b["median"]) <= max(a["span"], b["span"]))


def summarize(out):
    stats = {}
    for module in ("calendar", "grading"):
        path = out / f"{module}-cpu.json"
        if not path.exists():
            continue
        data = read(out, f"{module}-cpu")
        assert data["protocol"] == PROTOCOL
        rows = [r for r in data["rows"] if not r["warmup"]]
        modes = sorted({row["p"] for row in rows})
        if not modes or len(rows) != 5 * len(modes):
            continue
        base = median(r["wall_ns"] for r in rows if not r["p"])
        table = []
        for p in modes:
            group = [r for r in rows if r["p"] == p]
            assert len(group) == 5
            w = spread([r["wall_ns"]/1e6 for r in group])
            s = (base/1e6)/w["median"]
            cpu = median(sum(worker["cpu_ns"] for worker in r["processes"])/1e6 for r in group)
            peak = max(max_overlap(r["processes"]) for r in group)
            table.append(dict(p="seq" if p == 0 else p, **w, speedup=s,
                              efficiency=s/p if p else None,
                              amdahl_fraction=(1/s-1/p)/(1-1/p) if p > 1 else None,
                              worker_cpu_ms=cpu, max_overlap=peak))
        stats[f"{module}-cpu"] = table
    for label, key, work in (("calendar-io", "mode", lambda r: len(r["calls"])),
                             ("runner-io", "k", lambda r: r["successful"]),
                             ("celery", "replicas", lambda r: r["correct"])):
        if not (out / f"{label}.json").exists():
            continue
        rows = [r for r in read(out, label)["rows"] if not r["warmup"]]
        table = []
        for number in sorted({r[key] for r in rows}):
            group = [r for r in rows if r[key] == number]
            item = dict(executors=number, runs=len(group), **spread([r["wall_ns"]/1e6 for r in group]),
                        q=median(work(r)*1e9/r["wall_ns"] for r in group), jobs=sum(work(r) for r in group))
            if label == "runner-io":
                item.update(http=sum(len(calls) for r in group for _, calls in r["results"]),
                            busy=sum(call["http"] == 503 for r in group for _, calls in r["results"] for call in calls),
                            equal=all(r["equivalent"] for r in group))
                completed = [(result, calls) for r in group for result, calls in r["results"] if result is not None]
                item.update(rtt_ms=median((calls[-1]["end_ns"]-calls[-1]["start_ns"])/1e6 for _,calls in completed)
                            if completed else None, attach_inspect_ms=median(result["elapsed_ms"] for result,calls
                            in completed if result["elapsed_ms"] is not None) if any(result["elapsed_ms"] is not None
                            for result,calls in completed) else None)
            if label == "celery":
                p95 = [r["p95_s"] for r in group if r["p95_s"] is not None]
                item.update(p95=median(p95) if p95 else None, q_span=spread(
                    [work(r)*1e9/r["wall_ns"] for r in group]),
                    equal=all(r["correct"] == 24 and r["one_submission_per_recipient"] for r in group),
                    extra_runs=sum(a["runs"]-1 for r in group for a in r["attempts"].values() if a["runs"] > 1))
            table.append(item)
        stats[label] = table
    for module in ("calendar", "grading"):
        label = f"{module}-race"
        if not (out / f"{label}.json").exists():
            continue
        rows = read(out, label)["rows"]
        stats[label] = []
        for mode in ("unsafe", "lock", "merge"):
            widened = [r for r in rows if r["mode"] == mode and r["widened"]]
            clean = [r["elapsed_ns"]/1e6 for r in rows if r["mode"] == mode and not r["widened"] and not r["warmup"]]
            stats[label].append(dict(mode=mode, violations=sum(not r["equivalent"] for r in widened),
                                    runs=len(widened), max_mismatches=max(r["mismatches"] for r in widened),
                                    **(spread(clean) if clean else {})))
    for label in ("calendar-ab-pz02", "calendar-ab-postgres"):
        path = out / f"{label}.json"
        if not path.exists():
            continue
        data = read(out, label)
        table = []
        for mode in ("A", "B"):
            group = [r for r in data["rows"] if r["mode"] == mode and not r["warmup"]]
            assert len(group) == 5 and all(r["equivalent"] for r in group)
            per_call = [median((call["end_ns"]-call["start_ns"])/1e6 for call in r["calls"]) for r in group]
            counts = {call["sql_count"] for r in group for call in r["calls"]}
            table.append(dict(mode=mode, database=data["database"], n=len(group), **spread(per_call),
                              batch_ms=median(r["wall_ns"]/1e6 for r in group), sql=sorted(counts),
                              series=per_call))
        a, b = table
        b["reduction_pct"] = 100*(1-b["median"]/a["median"])
        b["undetermined"] = undetermined(a, b)
        stats[label] = table
    return stats


def max_overlap(processes):
    edges = sorted((value, change) for worker in processes for value, change in
                   ((worker["start_ns"], 1), (worker["end_ns"], -1)))
    active = peak = 0
    for _, step in edges:
        active += step
        peak = max(peak, active)
    return peak


def cell(value):
    if isinstance(value, float):
        return f"{value:.3f}"
    if value is None:
        return "—"
    if isinstance(value, list):
        return ", ".join(cell(v) for v in value)
    return str(value)


def table(rows, cols):
    header = "".join(f"<th>{escape(title)}</th>" for _, title in cols)
    body = "".join("<tr>"+"".join("<td>"+escape(cell(row.get(key)))+"</td>" for key,_ in cols)
                   +"</tr>" for row in rows)
    return "<table><thead><tr>"+header+"</tr></thead><tbody>"+body+"</tbody></table>"


def page(title, lede, body):
    return f"""<!doctype html><meta charset="utf-8"><html lang="ru"><title>{title}</title>
<style>
*{{box-sizing:border-box}} body{{margin:0;padding:48px 52px;font:18px 'Segoe UI',sans-serif;
background:#f3f6fa;color:#14243d}} main{{max-width:1380px;margin:auto}} h1{{font-size:38px;margin:12px 0}}
header{{color:#405981;font-size:15px}} p{{line-height:1.55}} code,pre{{font:16px Consolas,monospace}}
pre{{margin:12px 0;white-space:pre-wrap;background:#182941;color:#e8f2ff;padding:18px;border-radius:8px}}
table{{width:100%;border-collapse:collapse;background:white;margin:20px auto}}
th,td{{padding:14px 12px;border-bottom:1px solid #d5deeb;text-align:left}} th{{background:#e2ebf7}}
small{{color:#405981}}
</style><main><header>МДК.01.04 · ПЗ №4 · Артём Исаков, С324 · TutorFlow</header><h1>{title}</h1>
<p>{lede}</p>{body}<small>Протокол {PROTOCOL}</small></main></html>"""


RANGE = [("min", "Мин., мс"), ("median", "Медиана, мс"), ("max", "Макс., мс"), ("span", "Размах, мс"),
         ("relative_span", "Размах / медиана")]


def figures(out, stats, raw_folder=None):
    if raw_folder is None:
        raw_folder = out
    pages = out / "views"
    pages.mkdir(exist_ok=True)
    views = {}
    if "calendar-cpu" in stats:
        raw = read(raw_folder, "calendar-cpu")
        source = "\n".join(inspect.getsource(getattr(execution, n)).strip() for n in
                           ("ranges", "sequential", "parallel", "merge"))
        views[1] = ("Рисунок 1 · Разбиение и слияние",
                    f'131 072 календарных снимка. Полное совпадение проверено в каждом запуске. SHA-256 результата <code>{raw["result_sha256"]}</code>.',
                    "<pre>"+escape(source)+"</pre>")
        views[2] = ("Рисунок 2 · Процессорное масштабирование",
                    ("Windows, 12 логических CPU, 131 072 записи, 2 прогрева, 5 замеров. "
                    "Полное wall-время включает пул и передачу результата. S = Tseq / Tp, E = S / p."),
                    table(stats["calendar-cpu"], [("p","p"), *RANGE, ("speedup","S"), ("efficiency","E"),
                                                  ("amdahl_fraction","f"), ("max_overlap","Пересечение")]))
    if "calendar-io" in stats:
        views[3] = ("Рисунок 3 · Чтение из PostgreSQL",
                    ("32 чтения, 8 преподавателей, тёплый кэш. Пул 8 без переполнения, отдельная Session "
                    "на операцию, последовательный режим обозначен k = 1. Проекции совпали."),
                    table(stats["calendar-io"], [("executors","k"), *RANGE, ("q","Чтений/с"), ("runs","Серий")]))
    if "calendar-race" in stats:
        raw = read(raw_folder, "calendar-race")
        ex = next((r for r in raw["rows"] if not r["equivalent"]), None)
        views[4] = ("Рисунок 4 · Воспроизведение гонки",
                    ("Инвариант — совпадают агрегаты по дню и виду и кратность каждого ID. "
                    "100 запусков с расширенным окном в каждом режиме. Выявление — сравнение со строгим Counter."),
                    table(stats["calendar-race"][:1], [("mode","Режим"),("runs","Запусков"),
                                                       ("violations","Нарушений"),("max_mismatches","Макс. нарушенных ключей")])
                    + "<pre>"+escape(json.dumps(ex, indent=2))+"</pre>")
        views[5] = ("Рисунок 5 · Синхронизация и стоимость",
                    "Проверка инварианта с расширенным окном, затем отдельно 2 прогрева и 5 замеров без искусственной паузы.",
                    table(stats["calendar-race"][1:], [("mode","Режим"),("runs","Проверок"),
                                                       ("violations","Нарушений"),*RANGE]))
    if "calendar-ab-pz02" in stats:
        a, b = stats["calendar-ab-pz02"]
        views[6] = ("Рисунок 6 · Базовая линия на входе ПЗ №2",
                    ("Исходная фикстура календаря, SQLite в памяти, 10.11.2026 по Москве. Пять блоков "
                    "по 32 полных календарных вызова с отдельной сессией, тёплый кэш, два прогрева."),
                    table([a], [("mode","Вариант"),("n","Серий"),("sql","SQL/вызов"),*RANGE,
                                ("series","Медианы пяти серий, мс")]))
        extra = stats.get("calendar-ab-postgres", [])
        views[7] = ("Рисунок 7 · Повторное измерение",
                    ("B меняет только Lesson.student → Student.user с selectinload на joinedload. "
                    "Результаты A и B совпали. PostgreSQL показан отдельной серией."),
                    "<h2>ПЗ №2 · SQLite</h2>"+table([a,b],[("mode","Вариант"),("sql","SQL/вызов"),*RANGE,
                    ("reduction_pct","Снижение времени, %")])
                    + "<h2>Масштабированный PostgreSQL</h2>"+table(extra,[("mode","Вариант"),
                    ("sql","SQL/вызов"),*RANGE,("reduction_pct","Снижение времени, %")]))
    for number, (title, lede, body) in views.items():
        (pages/f"{number:02d}.html").write_text(page(title, lede, body), encoding="utf-8")
    keys = [("grading-cpu", "CPU-проекция вердиктов", [("p","p"),*RANGE,("speedup","S"),
             ("efficiency","E"),("amdahl_fraction","f")]),
            ("runner-io", "HTTP к gVisor", [("executors","k"), *RANGE,("q","Работ/с"),
             ("jobs","Валидных работ"),("http","HTTP"),("busy","503")]),
            ("celery", "Путь через Redis и Celery", [("executors","Реплик"), *RANGE,("q","Работ/с"),
             ("p95","p95, с"),("jobs","Корректных"),("extra_runs","Повторных запусков")])]
    for name,title,cols in keys:
        if name in stats:
            (pages/f"{name}.html").write_text(page(title, "Дополнительное исследование проверки Python.",
                                                  table(stats[name],cols)), encoding="utf-8")


def export(out):
    stats = summarize(out)
    write(out / "summary.json", stats)
    for name, rows in stats.items():
        columns = list(dict.fromkeys(key for row in rows for key in row))
        with (out / f"{name}.csv").open("w", newline="", encoding="utf-8-sig") as file:
            writer = csv.DictWriter(file, fieldnames=columns)
            writer.writeheader()
            writer.writerows(rows)
    figures(out, stats)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    export(parser.parse_args().out)
