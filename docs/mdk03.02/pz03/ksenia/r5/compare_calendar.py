"""Проверка совместимости календарного ответа на двух закреплённых ревизиях."""

import argparse
from datetime import date
import importlib.util
import json
from pathlib import Path

from app import services
from app.models import User


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--fixture", type=Path, required=True)
args = parser.parse_args()
spec = importlib.util.spec_from_file_location("calendar_review_fixture", args.fixture)
fixture_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture_module)
fixture = fixture_module.calendar_db.__wrapped__()
try:
    case = next(fixture)
    db = case["db"]
    # Повторное чтение проверяет также наивные datetime, возвращаемые SQLite.
    db.expire_all()
    teacher = db.get(User, case["teacher_id"])
    other = db.get(User, case["other_teacher_id"])
    inputs = [
        ("all", teacher, None, None),
        ("inclusive_day", teacher, date(2026, 11, 10), date(2026, 11, 10)),
        ("lower", teacher, date(2026, 11, 11), None),
        ("upper", teacher, None, date(2026, 11, 10)),
        ("reversed", teacher, date(2026, 11, 11), date(2026, 11, 10)),
        ("other_teacher", other, None, None),
        ("empty_teacher", User(id=99999), None, None),
        ("no_lessons_with_reviews", teacher, date(2027, 1, 1), date(2027, 1, 2)),
    ]
    result = {}
    for label, owner, lower, upper in inputs:
        result[label] = services.calendar_events(db, owner, date_from=lower, date_to=upper)
    print(json.dumps({"module": str(Path(services.__file__).resolve()), "cases": result}, ensure_ascii=False, indent=2))
finally:
    fixture.close()
