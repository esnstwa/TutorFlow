"""Publication-ready charts from the recorded summary, using matplotlib."""
import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


def errorbars(ax, rows, x, key, label):
    values = [row[key] for row in rows]
    if key == "median":
        errors = [[row[key]-row["min"] for row in rows], [row["max"]-row[key] for row in rows]]
        ax.errorbar(x, values, yerr=errors, marker="o", capsize=4, label=label)
    else:
        ax.plot(x, values, "o-", label=label)


def main(out):
    stats = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    folder = out / "charts"
    folder.mkdir(exist_ok=True)
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.1), layout="constrained")
    for module, label in (("calendar", "Календарь"), ("grading", "Проверка Python")):
        rows = [r for r in stats.get(f"{module}-cpu", []) if r["p"] != "seq"]
        if not rows:
            continue
        x = [r["p"] for r in rows]
        errorbars(axes[0], rows, x, "speedup", label)
        errorbars(axes[1], rows, x, "efficiency", label)
    for axis, title, y in ((axes[0], "Ускорение", "S"), (axes[1], "Эффективность", "E")):
        axis.set(title=title, xlabel="Количество процессов", ylabel=y, xticks=[1, 2, 4, 8, 12])
        axis.axhline(1, color="grey", linestyle="--", linewidth=1)
        axis.grid(alpha=.22)
        axis.legend()
    fig.savefig(folder/"cpu-scaling.png", dpi=180)
    plt.close(fig)
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.1), layout="constrained")
    for axis, key, title in zip(axes, ("calendar-ab-pz02", "calendar-ab-postgres"),
                                ("Вход ПЗ №2 · SQLite", "Масштабированный PostgreSQL"), strict=True):
        if key in stats:
            errorbars(axis, stats[key], ["A · selectinload", "B · joinedload"], "median", title)
        axis.set(title=title, ylabel="Медиана вызова, мс")
        axis.grid(axis="y", alpha=.22)
    fig.savefig(folder/"calendar-loaders.png", dpi=180)
    plt.close(fig)
    fig, axes = plt.subplots(1, 3, figsize=(12, 4.1), layout="constrained")
    for axis, key, title in zip(axes, ("calendar-io", "runner-io", "celery"),
                                ("Чтение календаря", "HTTP к gVisor", "Реплики Celery"), strict=True):
        if key in stats:
            rows = stats[key]
            x = [row["executors"] for row in rows]
            errorbars(axis, rows, x, "q", title)
            axis.set_xticks(x)
        else:
            axis.text(.5, .5, "Только прогрев\nНет зачётных серий",
                      transform=axis.transAxes, ha="center", va="center")
            axis.set_xticks([])
            axis.set_yticks([])
        axis.set(title=title, xlabel="Исполнители", ylabel="Успешные работы / с")
        axis.grid(alpha=.22)
    fig.savefig(folder/"io-throughput.png", dpi=180)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    main(parser.parse_args().out)
