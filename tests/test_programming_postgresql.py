"""Programming workflow tests with independent PostgreSQL transactions and real sessions."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import os
from threading import Barrier, Event
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.core.database import Base, get_db
from app.core.security import hash_password
from app.main import app
from app.models import HomeworkSubmission, Student, User
from app.programming import queue
from app.programming.grading import RunResult
from app.programming.models import Attempt, TestSuite as Suite

PASSWORD = "TutorFlow-test-only_42"
ORIGIN = "https://testserver"


@pytest.fixture
def postgres(monkeypatch):
    url = os.getenv("TUTORFLOW_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Set TUTORFLOW_TEST_POSTGRES_URL to a disposable PostgreSQL database")
    schema = f"tf_programming_{uuid4().hex}"
    admin = create_engine(url)
    assert admin.dialect.name == "postgresql"
    with admin.begin() as conn:
        conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def database():
        with sessions() as db:
            yield db

    try:
        Base.metadata.create_all(engine)
        password_hash = hash_password(PASSWORD)
        with sessions.begin() as db:
            recipient_id = None
            for index in (1, 2):
                teacher = User(email=f"teacher{index}@example.com", first_name="Teacher",
                               last_name=str(index), role="teacher", password_hash=password_hash)
                student = User(email=f"student{index}@example.com", first_name="Student",
                               last_name=str(index), role="student", password_hash=password_hash)
                db.add_all([teacher, student])
                db.flush()
                pupil = Student(teacher_id=teacher.id, user_id=student.id, email=student.email,
                                first_name=student.first_name, last_name=student.last_name,
                                subject="Math", grade="8")
                db.add(pupil)
                db.flush()
                recipient_id = pupil.id if index == 1 else recipient_id
        monkeypatch.setitem(app.dependency_overrides, get_db, database)
        monkeypatch.setattr(settings, "app_env", "test")
        monkeypatch.setattr(settings, "programming_enabled", True)
        yield sessions, recipient_id
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
        admin.dispose()


@pytest.fixture
def accounts():
    clients = []

    def login(role, index=1):
        client = TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN})
        clients.append(client)
        response = client.post("/api/auth/login", json={
            "email": f"{role}{index}@example.com", "password": PASSWORD,
        })
        assert response.status_code == 200
        client.headers.update({"X-CSRF-Token": response.json()["csrf_token"]})
        return client

    yield login
    for client in clients:
        client.close()


def suite(expected="original"):
    return {"tests": [{"number": 1, "public": False, "stdin": "hidden-input", "expected": expected}]}


def create_task(client, student_id):
    response = client.post("/api/homework", json={
        "title": "PostgreSQL task", "description": "Write one line", "kind": "programming",
        "recipient_ids": [student_id], "programming": suite(),
    })
    assert response.status_code == 200, response.text
    homework = response.json()["homework"]
    return homework["id"], homework["recipients"][0]["id"]


def submit(client, recipient_id, version=1):
    return client.post(f"/api/student/homework/{recipient_id}/programming/attempts", json={
        "mode": "full", "source": "print('original')", "version": version,
    })


class Answer:
    def __init__(self, value="original", entered=None, release=None):
        self.value = value
        self.entered = entered
        self.release = release

    def run(self, source, stdin):
        if self.entered is not None:
            self.entered.set()
            assert self.release.wait(15), "timed out waiting for the test to release this worker"
        return RunResult(status="accepted", stdout=self.value)


def test_concurrent_submission_dispatch_and_duplicate_delivery(postgres, accounts):
    sessions, student_id = postgres
    _, recipient = create_task(accounts("teacher"), student_id)
    clients = [accounts("student") for _ in range(3)]
    gate = Barrier(3)

    def send(client):
        gate.wait(10)
        return submit(client, recipient)

    with ThreadPoolExecutor(max_workers=3) as pool:
        responses = list(pool.map(send, clients))
    assert sorted(response.status_code for response in responses) == [202, 202, 409]
    attempts = {response.json()["id"] for response in responses if response.status_code == 202}

    selected, announce, continue_publish = [], Event(), Event()

    def hold_publication(attempt_id):
        selected.append(attempt_id)
        announce.set()
        assert continue_publish.wait(15)

    def dispatch(publish):
        with sessions() as db:
            return queue.dispatch_one(db, publish)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(dispatch, hold_publication)
        try:
            assert announce.wait(10)
            assert pool.submit(dispatch, selected.append).result(10)
        finally:
            continue_publish.set()
        assert first.result(10)
    assert set(selected) == attempts and len(selected) == 2

    first_started, second_started, finish = Event(), Event(), Event()
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = [
            pool.submit(queue.process_attempt, sessions, Answer(entered=event, release=finish), attempt_id)
            for event, attempt_id in zip((first_started, second_started), selected, strict=True)
        ]
        try:
            assert first_started.wait(10) and second_started.wait(10)
            # A concurrently redelivered ID must not call the runner.
            duplicate = Answer(entered=Event(), release=finish)
            pool.submit(queue.process_attempt, sessions, duplicate, selected[0]).result(10)
            assert not duplicate.entered.is_set()
        finally:
            finish.set()
        for job in jobs:
            job.result(10)
    queue.process_attempt(sessions, duplicate, selected[0])
    assert not duplicate.entered.is_set()
    with sessions() as db:
        rows = list(db.scalars(select(Attempt).where(Attempt.id.in_(attempts))))
        assert {(row.status, row.runs, row.score) for row in rows} == {("accepted", 1, 100)}
        assert len({row.submission_id for row in rows}) == 2 and all(row.submission_id for row in rows)
        assert len(list(db.scalars(select(HomeworkSubmission).where(
            HomeworkSubmission.homework_recipient_id == recipient,
        )))) == 2


def test_expired_lease_late_result_is_discarded(postgres, accounts, monkeypatch):
    sessions, student_id = postgres
    _, recipient = create_task(accounts("teacher"), student_id)
    response = submit(accounts("student"), recipient)
    assert response.status_code == 202
    attempt_id = response.json()["id"]
    entered, finish = Event(), Event()
    with ThreadPoolExecutor(max_workers=1) as pool:
        job = pool.submit(queue.process_attempt, sessions, Answer("stale", entered, finish), attempt_id)
        try:
            assert entered.wait(10)
            with sessions() as db:
                row = db.get(Attempt, attempt_id)
                assert (row.status, row.runs) == ("running", 1)
                first_token = row.lease_token
                lease_end = row.available_at
            # Advance only the test clock here. The runtime evidence waits the real lease.
            monkeypatch.setattr(queue, "now", lambda: lease_end + timedelta(seconds=1))
            ids = []
            with sessions() as db:
                assert queue.dispatch_one(db, ids.append)
            assert ids == [attempt_id]

            class CheckLease(Answer):
                def run(self, source, stdin):
                    with sessions() as db:
                        row = db.get(Attempt, attempt_id)
                        assert row.lease_token not in (first_token, None)
                    return super().run(source, stdin)

            queue.process_attempt(sessions, CheckLease(), attempt_id)
        finally:
            finish.set()
        job.result(10)
    with sessions() as db:
        row = db.get(Attempt, attempt_id)
        assert (row.status, row.runs, row.score, row.lease_token) == ("accepted", 2, 100, None)
        assert row.results[0]["stdout"] == "original"
        assert len(list(db.scalars(select(HomeworkSubmission).where(
            HomeworkSubmission.homework_recipient_id == recipient,
        )))) == 1


def test_concurrent_test_revisions_keep_history_and_roles(postgres, accounts, monkeypatch):
    sessions, student_id = postgres
    teacher, student = accounts("teacher"), accounts("student")
    homework, recipient = create_task(teacher, student_id)
    path = f"/api/student/homework/{recipient}/programming"
    teacher_result = f"/api/homework-recipients/{recipient}/programming/attempts"
    result = submit(student, recipient)
    assert result.status_code == 202
    attempt_id = result.json()["id"]
    entered, finish = Event(), Event()
    editors = [accounts("teacher"), accounts("teacher")]
    gate = Barrier(2)

    def edit(item):
        editor, label = item
        gate.wait(10)
        return editor.patch(f"/api/homework/{homework}", json={"programming": suite(label)})

    with ThreadPoolExecutor(max_workers=3) as pool:
        check = pool.submit(queue.process_attempt, sessions, Answer(entered=entered, release=finish), attempt_id)
        try:
            assert entered.wait(10)
            responses = list(pool.map(edit, zip(editors, ("revision-a", "revision-b"), strict=True)))
            assert all(response.status_code == 200 for response in responses)
        finally:
            finish.set()
        check.result(10)
    with sessions() as db:
        suites = list(db.scalars(select(Suite).where(Suite.homework_id == homework).order_by(Suite.version)))
        assert [row.version for row in suites] == [1, 2, 3]
        assert suites[0].tests[0].expected == "original"
        assert {row.tests[0].expected for row in suites[1:]} == {"revision-a", "revision-b"}

    owner_read = teacher.get(f"{teacher_result}/{attempt_id}")
    assert owner_read.status_code == 200
    assert (owner_read.json()["version"], owner_read.json()["score"]) == (1, 100)
    assert owner_read.json()["results"][0]["expected"] == "original"
    visible = student.get(f"{path}/attempts/{attempt_id}")
    assert visible.status_code == 200
    assert visible.json()["results"] == [{"number": 1, "public": False, "status": "accepted"}]
    assert student.get(path).json()["tests"] == []
    assert student.get(path).json()["version"] == 3
    download_url = f"{teacher_result}/{attempt_id}/source"
    assert teacher.get(download_url).content == b"print('original')"
    assert student.get(download_url).status_code == 403
    assert teacher.get(f"{teacher_result}/{uuid4().hex}/source").status_code == 404
    assert student.get(f"{teacher_result}/{attempt_id}").status_code == 403
    assert teacher.get(f"{path}/attempts/{attempt_id}").status_code == 403
    stranger_teacher = accounts("teacher", 2)
    assert stranger_teacher.get(f"/api/homework/{homework}/programming").status_code == 404
    assert stranger_teacher.patch(f"/api/homework/{homework}", json={"programming": suite()}).status_code == 404
    assert stranger_teacher.get(f"{teacher_result}/{attempt_id}").status_code == 404
    assert stranger_teacher.get(download_url).status_code == 404
    stranger_student = accounts("student", 2)
    assert stranger_student.get(f"{path}/attempts/{attempt_id}").status_code == 404
    assert stranger_student.get(f"{path}/attempts").status_code == 404
    assert submit(stranger_student, recipient).status_code == 404
    with TestClient(app, base_url=ORIGIN) as anonymous:
        assert anonymous.get(f"{path}/attempts/{attempt_id}").status_code == 401
        assert anonymous.get(download_url).status_code == 401

    monkeypatch.setattr(settings, "app_env", "production")
    assert settings.programming_enabled and not student.get(path).json()["can_submit"]
    assert submit(student, recipient).status_code == 503
    with sessions() as db:
        assert list(db.scalars(select(Attempt.id).where(Attempt.recipient_id == recipient))) == [attempt_id]


@pytest.mark.parametrize("first", ["teacher", "student"])
def test_submission_and_suite_edit_serialize_on_the_homework(postgres, accounts, first):
    sessions, student_id = postgres
    teacher, student = accounts("teacher"), accounts("student")
    homework, recipient = create_task(teacher, student_id)
    suite_path = f"/api/student/homework/{recipient}/programming"
    observed = student.get(suite_path).json()["version"]
    engine = sessions.kw["bind"]
    locked, other_entered, release = Event(), Event(), Event()
    first_lock = "FOR UPDATE" if first == "teacher" else "FOR SHARE"
    other_lock = "FOR SHARE" if first == "teacher" else "FOR UPDATE"

    def homework_lock(statement, mode):
        return "FROM homeworks" in statement and statement.rstrip().endswith(mode)

    def hold_first_lock(conn, cursor, statement, params, context, many):
        if homework_lock(statement, first_lock):
            locked.set()
            assert release.wait(15)

    def see_other_lock(conn, cursor, statement, params, context, many):
        if homework_lock(statement, other_lock):
            other_entered.set()

    operations = {
        "teacher": lambda: teacher.patch(f"/api/homework/{homework}", json={"programming": suite("updated")}),
        "student": lambda: submit(student, recipient, observed),
    }
    event.listen(engine, "after_cursor_execute", hold_first_lock)
    event.listen(engine, "before_cursor_execute", see_other_lock)
    second = "student" if first == "teacher" else "teacher"
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            one = pool.submit(operations[first])
            try:
                assert locked.wait(10), "the first operation did not acquire the homework lock"
                two = pool.submit(operations[second])
                assert other_entered.wait(10), "the second operation did not reach the same lock"
                assert not two.done()
            finally:
                release.set()
            replies = {first: one.result(10), second: two.result(10)}
    finally:
        event.remove(engine, "after_cursor_execute", hold_first_lock)
        event.remove(engine, "before_cursor_execute", see_other_lock)

    assert replies["teacher"].status_code == 200
    assert student.get(suite_path).json()["version"] == 2
    if first == "teacher":
        assert replies["student"].status_code == 409
        assert student.get(suite_path + "/attempts").json() == {
            "attempts": [], "next": None, "recipient_status": "ASSIGNED", "recipient_label": "Выполняет",
        }
        with sessions() as db:
            assert db.scalar(select(HomeworkSubmission.id).where(
                HomeworkSubmission.homework_recipient_id == recipient,
            )) is None
            assert not queue.dispatch_one(db, lambda _: pytest.fail("A rejected attempt became dispatchable"))
    else:
        assert replies["student"].status_code == 202
        attempt = student.get(f"{suite_path}/attempts/{replies['student'].json()['id']}").json()
        assert attempt["version"] == observed
