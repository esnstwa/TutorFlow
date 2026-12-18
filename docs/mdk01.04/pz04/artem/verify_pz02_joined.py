"""Run the unchanged tests from the PZ2 tag against the designated adapter."""

import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import ClassVar

import pytest
from joined_source import JoinedCalendarSource

import app.schedule.sqlalchemy_source as adapter_module
from app import services

TAG = "0104-pz02-artem-v1"
FILES = ("test_schedule_calendar.py", "test_schedule_calendar_sqlalchemy.py", "test_schedule_pz02.py")


class ObservedJoinedSource(JoinedCalendarSource):
    calls: ClassVar[list[str]] = []

    def lessons_for_teacher(self, *args, **kwargs):
        self.calls.append("lessons")
        return super().lessons_for_teacher(*args, **kwargs)

    def submissions_for_teacher(self, *args, **kwargs):
        self.calls.append("submissions")
        return super().submissions_for_teacher(*args, **kwargs)


class CallsPerTest:
    def __init__(self):
        self.counts = {}

    def pytest_runtest_logreport(self, report):
        if report.when == "call":
            self.counts[report.nodeid.split("::")[-1]] = tuple(ObservedJoinedSource.calls)
            ObservedJoinedSource.calls.clear()


def main():
    plugin = CallsPerTest()
    with TemporaryDirectory(prefix="pz04-pz02-") as raw, pytest.MonkeyPatch.context() as patch:
        folder = Path(raw)
        for filename in FILES:
            spec = f"{TAG}:tests/{filename}"
            target = folder / filename
            target.write_bytes(subprocess.check_output(["git", "show", spec]))
            blob = subprocess.check_output(["git", "rev-parse", spec], text=True).strip()
            assert subprocess.check_output(["git", "hash-object", target], text=True).strip() == blob
            print(f"{filename} {blob}", flush=True)

        patch.setattr(adapter_module, "SQLAlchemyCalendarEventSource", ObservedJoinedSource)
        patch.setattr(services, "SQLAlchemyCalendarEventSource", ObservedJoinedSource)
        result = pytest.main(["-q", "-rA", str(folder)], plugins=[plugin])
    if result:
        return result
    for name in ("test_sqlalchemy_source_scopes_orders_and_preserves_calendar_rows",
                 "test_shared_consumer_returns_same_calendar_for_both_sources"):
        assert {"lessons", "submissions"} <= set(plugin.counts[name])
    called = {name: calls for name, calls in plugin.counts.items() if calls}
    for name, calls in sorted(called.items()):
        print(f"JOINED {name} lessons={calls.count('lessons')} submissions={calls.count('submissions')}")
    assert {"lessons", "submissions"} <= set(called["test_a_sch_20_schedule_page_renders_created_lesson"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
