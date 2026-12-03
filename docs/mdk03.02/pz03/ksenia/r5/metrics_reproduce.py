"""Повторное получение выбранных CC; исходные результаты не перезаписываются."""
import argparse
import json
from pathlib import Path
from radon.complexity import cc_visit

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("workspace", type=Path, help="Каталог с изолированными before и after")
root = parser.parse_args().workspace.resolve()
selected = {
    "before": {"app/services.py": {"localize", "calendar_events"}},
    "after": {
        "app/services.py": {"calendar_events"},
        "app/schedule/calendar.py": {"localize", "CalendarEventSource.lessons_for_teacher", "CalendarEventSource.submissions_for_teacher", "CalendarEventService.list_events", "InMemoryCalendarEventSource.lessons_for_teacher", "InMemoryCalendarEventSource.submissions_for_teacher"},
        "app/schedule/sqlalchemy_source.py": {"SQLAlchemyCalendarEventSource.lessons_for_teacher", "SQLAlchemyCalendarEventSource.submissions_for_teacher"},
    },
}
result = []
for phase, files in selected.items():
    for filename, names in files.items():
        blocks = cc_visit((root / phase / filename).read_text(encoding="utf-8"))
        candidates = []
        for block in blocks:
            if hasattr(block, "methods"):
                candidates.extend((block.name + "." + method.name, method) for method in block.methods)
            else:
                candidates.append((block.name, block))
        for name, block in candidates:
            if name in names:
                result.append({"phase": phase, "file": filename, "function": name, "line": block.lineno, "CC": block.complexity})
print(json.dumps(result, ensure_ascii=False, indent=2))
