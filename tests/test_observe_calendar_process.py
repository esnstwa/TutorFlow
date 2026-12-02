import os
import sys

import pytest

from scripts import observe_calendar_process


pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="requires Linux procfs")


def test_wait_for_database_release_times_out_while_fd_is_open(tmp_path):
    database = tmp_path / "calendar.sqlite3"
    with database.open("wb"):
        with pytest.raises(TimeoutError, match=r"still holds .*calendar\.sqlite3"):
            observe_calendar_process.wait_for_database_release(os.getpid(), database, timeout=0)


def test_wait_for_database_release_rechecks_after_fd_closes(tmp_path, monkeypatch):
    database = tmp_path / "calendar.sqlite3"
    with database.open("wb") as descriptor:
        monkeypatch.setattr(observe_calendar_process.time, "sleep", lambda _: descriptor.close())
        observe_calendar_process.wait_for_database_release(os.getpid(), database)
        assert descriptor.closed
