"""Воспроизводимый расчёт Р4 по зафиксированному правилу Radon 6.0.1."""

import argparse
import ast
from collections import Counter
import hashlib
from importlib.metadata import version
import json
import math
from pathlib import Path
import subprocess
import sys

from radon.complexity import cc_visit
from radon.metrics import h_visit


REVISION = "9e45692f8832ff0a2d9e64965cce370c187a838e"
SOURCE = "app/student/assignments.py"
FUNCTIONS = ("assignment_row", "workspace_context")


def decision_points(function):
    points = Counter()
    for node in ast.walk(function):
        if isinstance(node, ast.If):
            points["if"] += 1
        elif isinstance(node, ast.IfExp):
            points["условное выражение"] += 1
        elif isinstance(node, ast.BoolOp):
            points["and/or"] += len(node.values) - 1
        elif isinstance(node, ast.comprehension):
            points["генератор comprehension"] += 1
            points["фильтр comprehension"] += len(node.ifs)
    return {key: value for key, value in points.items() if value}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", type=Path, help="Сохранить новый файл результатов JSON")
    parser.add_argument("--details", action="store_true", help="Показать точки решения и ручную сверку")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[5]
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    if revision != REVISION:
        raise SystemExit("Нужна зафиксированная версия " + REVISION)
    subprocess.run(["git", "diff", "--exit-code", "HEAD", "--", SOURCE], cwd=root, check=True)
    if version("radon") != "6.0.1":
        raise SystemExit("Нужен Radon 6.0.1")
    if sys.version_info[:2] != (3, 13):
        raise SystemExit("Для этого комплекта нужен CPython 3.13")

    source = (root / SOURCE).read_text(encoding="utf-8")
    functions = {node.name: node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef)}
    halstead = dict(h_visit(source).functions)
    complexity = {block.name: block.complexity for block in cc_visit(source)}
    rows = []
    for name in FUNCTIONS:
        report = halstead[name]
        n1, n2, N1, N2 = report.h1, report.h2, report.N1, report.N2
        n, N = n1 + n2, N1 + N2
        V = N * math.log2(n) if n else 0
        D = (n1 / 2) * (N2 / n2) if n2 else 0
        E, B = D * V, V / 3000
        for calculated, actual in ((V, report.volume), (D, report.difficulty), (E, report.effort), (B, report.bugs)):
            if not math.isclose(calculated, actual, rel_tol=1e-12, abs_tol=1e-12):
                raise SystemExit("Формулы не совпали с Radon: " + name)
        points = decision_points(functions[name])
        if complexity[name] != 1 + sum(points.values()):
            raise SystemExit("Ручное правило CC не совпало с Radon: " + name)
        rows.append({
            "function": name, "line": functions[name].lineno, "end_line": functions[name].end_lineno,
            "n1": n1, "n2": n2, "N1": N1, "N2": N2, "n": n, "N": N,
            "V": V, "D": D, "E": E, "B": B, "CC": complexity[name], "decision_points": points,
            "CC_without_comprehensions": complexity[name] - points.get("генератор comprehension", 0) - points.get("фильтр comprehension", 0),
        })

    # Ручная сверка: перечислены все учитываемые выражения короткой функции.
    expressions = Counter(ast.unparse(node) for node in ast.walk(functions["assignment_row"])
                          if isinstance(node, (ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.AugAssign, ast.Compare)))
    expected_expressions = Counter({"status == 'ASSIGNED'": 1, "status in ACTIVE_STATUSES": 1, "due.month - 1": 1})
    if expressions != expected_expressions:
        raise SystemExit("Фрагмент ручной сверки изменился")
    operators = {"Eq (==)": 1, "In (in)": 1, "Sub (-)": 1}
    operands = {"status": 2, "'ASSIGNED'": 1, "ACTIVE_STATUSES": 1, "due.month (у Radon: month)": 1, "1": 1}
    manual = (len(operators), len(operands), sum(operators.values()), sum(operands.values()))
    measured = tuple(rows[0][key] for key in ("n1", "n2", "N1", "N2"))
    if manual != measured:
        raise SystemExit("Ручные исходные числа не совпали с Radon")

    result = {
        "revision": revision, "source": SOURCE,
        "source_sha256_lf": hashlib.sha256(source.encode("utf-8")).hexdigest(),
        "rules_version": 1,
        "rules_sha256_lf": hashlib.sha256((Path(__file__).with_name("rules.md")).read_text(encoding="utf-8").encode("utf-8")).hexdigest(),
        "radon": version("radon"), "python": sys.version.split()[0], "functions": rows,
        "manual_assignment_row": {"expressions": dict(expressions), "operators": operators, "operands": operands, "matched": True},
    }
    print("Исходный commit:", revision)
    print("Файл:", SOURCE, "| Radon", result["radon"], "| CPython", result["python"], "| правило 1")
    print("SHA-256 исходника (LF):", result["source_sha256_lf"])
    print("Функция              n1 n2 N1 N2  n  N       V       D        E        B  CC")
    for row in rows:
        print(f"{row['function']:20} {row['n1']:2} {row['n2']:2} {row['N1']:2} {row['N2']:2} {row['n']:2} {row['N']:2} "
              f"{row['V']:7.3f} {row['D']:7.3f} {row['E']:8.3f} {row['B']:8.6f} {row['CC']:3}")
    print("Ручная проверка assignment_row: n1=3, n2=5, N1=3, N2=6; совпадение подтверждено.")
    if args.details:
        print("Операторы:", "; ".join(f"{name} x{count}" for name, count in operators.items()))
        print("Операнды:", "; ".join(f"{name} x{count}" for name, count in operands.items()))
        for row in rows:
            print(row["function"], "строки", row["line"], "—", row["end_line"], "точки:", row["decision_points"],
                  "CC без comprehension:", row["CC_without_comprehensions"])
    if args.json:
        if args.json.exists():
            raise SystemExit("Файл результатов уже существует; он не перезаписан")
        args.json.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
