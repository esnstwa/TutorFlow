from datetime import timedelta

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from app.core.auth import get_current_student, get_student_for_page
from app.core.config import settings
from app.main import app
from app.models import HomeworkRecipient
from app.programming.grading import RunResult, grade, normalize_output
from app.programming.models import Attempt, TestCase as Case
from app.programming.queue import LEASE_SECONDS, check_attempt, claim, dispatch_one, process_attempt
from app.programming.service import now
from tests.conftest import TestingSessionLocal

client = TestClient(app)


class Answers:
    def __init__(self, outputs):
        self.outputs = iter(outputs)
        self.inputs = []

    def run(self, source, stdin):
        self.inputs.append(stdin)
        return next(self.outputs)


def test_comparison_and_aggregate():
    assert normalize_output(" first \t\r\nnext\r\n \n") == " first\nnext"
    assert normalize_output("a  b") != normalize_output("a b")
    assert normalize_output("a\rb") != normalize_output("a\nb")
    assert normalize_output("a\n\nb") != normalize_output("a\nb")
    runner = Answers([RunResult(status="accepted", stdout="7\r\n"), RunResult(status="runtime_error")])
    cases = [Case(number=1, stdin="3 4", expected="7"), Case(number=2, stdin="2", expected="2")]
    status, score, results = grade(runner, "program", cases)
    assert (status, score) == ("runtime_error", 50)
    assert [row["status"] for row in results] == ["accepted", "runtime_error"]


def create_program():
    suite = {"input_format": "Два числа", "tests": [
        {"stdin": "2 3", "expected": "5", "public": True, "number": 1},
        {"stdin": "PRIVATE_INPUT", "expected": "PRIVATE_EXPECTED", "public": False, "number": 2},
    ]}
    data = {"kind": "programming", "title": "Сумма", "description": "Сложи числа",
            "recipient_ids": [1], "programming": suite}
    response = client.post("/api/homework", json=data)
    assert response.status_code == 200, response.text
    homework = response.json()["homework"]
    return homework["id"], homework["recipients"][0]["id"], suite


@pytest.fixture
def programming(legacy_cabinet_auth, monkeypatch):
    monkeypatch.setitem(app.dependency_overrides, get_student_for_page,
                        app.dependency_overrides[get_current_student])
    monkeypatch.setattr(settings, "app_env", "test")
    monkeypatch.setattr(settings, "programming_enabled", True)
    ids = create_program()
    yield ids
    client.delete(f"/api/homework/{ids[0]}")


def submit(recipient, mode):
    base = f"/api/student/homework/{recipient}/programming"
    response = client.post(base + "/attempts",
                           json={"mode": mode, "source": "print(5)", "version": client.get(base).json()["version"]})
    assert response.status_code == 202, response.text
    return response.json()["id"]


def test_lifecycle_snapshot_permissions_and_duplicate_delivery(programming):
    homework, recipient, suite = programming
    base = f"/api/student/homework/{recipient}/programming"
    assert "PRIVATE" not in client.get(base).text
    assert "data-programming-edit" in client.get(f"/assignments/{homework}").text
    assert "data-programming-teacher" in client.get(f"/homework-recipients/{recipient}").text
    assert "data-programming-attempt-form" in client.get(f"/student/homework/{recipient}").text
    assert client.post(f"/api/student/homework/{recipient}/submissions", json={"comment": "x"}).status_code == 422
    example_id = submit(recipient, "examples")
    full_id = submit(recipient, "full")
    assert client.post(base + "/attempts", json={"mode": "full", "source": "print(5)", "version": client.get(base).json()["version"]}).status_code == 409
    suite["tests"] = [{"stdin": "", "expected": "new output", "public": True, "number": 1}]
    assert client.patch(f"/api/homework/{homework}", json={"programming": suite}).status_code == 200
    assert client.get(base).json()["version"] == 2

    preview = Answers([RunResult(status="accepted", stdout="5")])
    process_attempt(TestingSessionLocal, preview, example_id)
    assert preview.inputs == ["2 3"]
    with TestingSessionLocal() as db:
        assert db.get(HomeworkRecipient, recipient).status == "ASSIGNED"

    runner = Answers([RunResult(status="accepted", stdout="5"), RunResult(status="accepted", stdout="PRIVATE_OUTPUT")])
    process_attempt(TestingSessionLocal, runner, full_id)
    process_attempt(TestingSessionLocal, Answers([]), full_id)
    response = client.get(base + "/attempts/" + full_id)
    assert "PRIVATE" not in response.text
    body = response.json()
    assert (body["version"], body["score"], body["status"]) == (1, 50, "wrong_answer")
    assert body["results"][1] == {"number": 2, "public": False, "status": "wrong_answer"}
    teacher_url = f"/api/homework-recipients/{recipient}"
    teacher_attempt = teacher_url + "/programming/attempts/" + full_id
    assert "PRIVATE_OUTPUT" in client.get(teacher_attempt).text
    assert client.get(teacher_attempt).json()["statement"]["version"] == 1
    assert client.get(teacher_attempt).json()["statement"]["input_format"] == "Два числа"
    download = client.get(teacher_attempt + "/source")
    assert download.content == b"print(5)"
    assert download.headers["Content-Disposition"] == 'attachment; filename="solution.py"'
    assert download.headers["Cache-Control"] == "private, no-store"
    assert client.get(teacher_url + "/programming/attempts").json()["review_available"]
    assert f'/homework-recipients/{recipient}' in client.get("/notifications").text
    second_homework, other, _ = create_program()
    try:
        assert client.get(f"/api/student/homework/{other}/programming/attempts/{full_id}").status_code == 404
    finally:
        client.delete(f"/api/homework/{second_homework}")
    with TestingSessionLocal() as db:
        assert db.get(Attempt, full_id).runs == 1
        assert len(db.get(HomeworkRecipient, recipient).submissions) == 1
    assert client.post(teacher_url + "/reviews", json={"action": "REVISION_REQUIRED", "programming_attempt_id": full_id}).status_code == 200
    retry = submit(recipient, "full")
    process_attempt(TestingSessionLocal, Answers([RunResult(status="accepted", stdout="new output")]), retry)
    assert client.get(base + "/attempts/" + retry).json()["score"] == 100
    assert client.post(teacher_url + "/reviews", json={"action": "COMPLETED", "programming_attempt_id": retry}).status_code == 200
    assert client.post(base + "/attempts", json={"mode": "full", "source": "print(5)", "version": client.get(base).json()["version"]}).status_code == 409
    assert client.get(base + "/attempts/" + full_id).json()["score"] == 50


def test_input_limits_and_required_statement(programming):
    homework, recipient, suite = programming
    base = f"/api/homework/{homework}"
    for data in ({"description": ""}, {"programming": {"tests": []}}, {"kind": "regular"}):
        assert client.patch(base, json=data).status_code == 422
    suite["tests"].append(suite["tests"][0])
    assert client.patch(base, json={"programming": suite}).status_code == 422
    suite["tests"].pop()
    suite["tests"][0]["stdin"] = "é" * 8193
    assert client.patch(base, json={"programming": suite}).status_code == 422
    assert client.get(base + "/programming").json()["version"] == 1
    student = f"/api/student/homework/{recipient}/programming/attempts"
    assert client.post(student, json={"mode": "full", "source": "я" * 33_000, "version": 1}).status_code == 422


def test_dispatch_broker_failure_and_expired_worker(programming):
    assert check_attempt.name == "tutorflow.programming.check_attempt"
    _, recipient, _ = programming
    attempt_id = submit(recipient, "full")

    def broker_failure(_):
        raise OSError("Redis unavailable")

    with pytest.raises(OSError), TestingSessionLocal() as db:
        dispatch_one(db, broker_failure)
    delivered = []
    with TestingSessionLocal() as db:
        assert dispatch_one(db, delivered.append)
        assert delivered == [attempt_id]
        job = claim(db, attempt_id)
        assert job is not None
        assert claim(db, attempt_id) is None
        db.get(Attempt, attempt_id).available_at = now() - timedelta(seconds=LEASE_SECONDS)
        db.commit()
        assert dispatch_one(db, delivered.append)

    for _ in range(2):
        process_attempt(TestingSessionLocal, Answers([RunResult(status="system_error")]), attempt_id)
    with TestingSessionLocal() as db:
        attempt = db.scalar(select(Attempt).where(Attempt.id == attempt_id))
        assert attempt.status == "system_error" and attempt.score is None and attempt.runs == 3
        assert db.get(HomeworkRecipient, recipient).status == "ASSIGNED"



def test_pending_autograde_is_separate_from_manual_review(programming):
    _, recipient, _ = programming
    first = submit(recipient, "full")
    answers = [RunResult(status="accepted", stdout="5"), RunResult(status="accepted", stdout="PRIVATE_EXPECTED")]
    process_attempt(TestingSessionLocal, Answers(answers), first)
    retry = submit(recipient, "full")
    teacher = f"/api/homework-recipients/{recipient}"
    history = client.get(teacher + "/programming/attempts").json()
    assert history["recipient_status"] == "SUBMITTED"
    assert not history["review_available"]
    assert history["attempts"][0]["id"] == retry
    assert history["attempts"][0]["status"] == "queued"
    assert client.post(teacher + "/reviews", json={"action": "COMPLETED", "programming_attempt_id": retry}).status_code == 422
    process_attempt(TestingSessionLocal, Answers(answers), retry)
    assert client.get(teacher + "/programming/attempts").json()["review_available"]
    assert client.post(teacher + "/reviews", json={
        "action": "COMPLETED", "teacher_comment": "Хорошая работа", "programming_attempt_id": retry,
    }).status_code == 200
    page = client.get(f"/homework-recipients/{recipient}").text
    assert "Хорошая работа" in page and "Решение преподавателя" in page


def test_teacher_history_filters_cursor_and_statement_only_revision(programming):
    homework, recipient, _ = programming
    old_solution = submit(recipient, "full")
    answers = [RunResult(status="accepted", stdout="5"), RunResult(status="accepted", stdout="PRIVATE_EXPECTED")]
    process_attempt(TestingSessionLocal, Answers(answers), old_solution)
    assert client.patch(f"/api/homework/{homework}", json={"description": "Условие новой версии"}).status_code == 200
    current = submit(recipient, "full")
    process_attempt(TestingSessionLocal, Answers(answers), current)
    examples = []
    for _ in range(31):
        attempt = submit(recipient, "examples")
        process_attempt(TestingSessionLocal, Answers(answers), attempt)
        examples.append(attempt)
    base = f"/api/homework-recipients/{recipient}"
    history = base + "/programming/attempts"
    first = client.get(history).json()
    assert first["counts"] == {"all": 33, "full": 2, "examples": 31}
    assert [row["id"] for row in first["attempts"]] == examples[-20:][::-1]
    assert first["latest_solution"]["id"] == current
    assert first["review_available"]
    assert client.get(history, params={"mode": "bad"}).status_code == 422
    assert [row["id"] for row in client.get(history, params={"mode": "full"}).json()["attempts"]] == [
        current, old_solution,
    ]
    rest = client.get(history, params={"mode": "examples", "before": first["next"]}).json()
    assert rest["next"] is None
    assert [row["id"] for row in rest["attempts"]] == examples[:11][::-1]
    for attempt_id, description, version in (
        (old_solution, "Сложи числа", 1), (current, "Условие новой версии", 2),
    ):
        detail = client.get(f"{history}/{attempt_id}").json()
        assert detail["statement"]["description"] == description
        assert detail["version"] == version
        assert detail["results"][1]["expected"] == "PRIVATE_EXPECTED"
    for target in ({}, {"programming_attempt_id": old_solution}, {"programming_attempt_id": examples[-1]}):
        assert client.post(base + "/reviews", json={"action": "COMPLETED", **target}).status_code == 422
    assert client.post(base + "/reviews", json={
        "action": "COMPLETED", "programming_attempt_id": current,
    }).status_code == 200


def test_assignment_card_uses_latest_full_attempt_and_active_version(programming):
    homework, recipient, suite = programming
    old = submit(recipient, "full")
    process_attempt(TestingSessionLocal, Answers([
        RunResult(status="accepted", stdout="5"), RunResult(status="accepted", stdout="PRIVATE_EXPECTED"),
    ]), old)
    assert client.patch(f"/api/homework/{homework}", json={
        "title": "Уточнённая сумма", "programming": suite,
    }).status_code == 200
    preview = submit(recipient, "examples")
    process_attempt(TestingSessionLocal, Answers([RunResult(status="accepted", stdout="0")]), preview)
    page = client.get(f"/assignments/{homework}")
    assert page.status_code == 200
    assert page.headers["Cache-Control"] == "private, no-store"
    assert "Уточнённая сумма" in page.text and "v2" in page.text
    assert "100 / 100" in page.text and "2 из 2 · версия 1" in page.text
    assert "PRIVATE" not in page.text
    assert "data-assignment-empty hidden" in page.text
    submit(recipient, "full")
    waiting = client.get(f"/assignments/{homework}").text
    assert "В очереди" in waiting and "версия 2" in waiting
    assert "100 / 100" not in waiting


@pytest.mark.parametrize("mode", ["examples", "full"])
def test_stale_student_version_cannot_create_work(programming, mode):
    homework, recipient, suite = programming
    base = f"/api/student/homework/{recipient}/programming"
    observed = client.get(base).json()["version"]
    assert client.patch(f"/api/homework/{homework}", json={
        "description": "Новое условие", "programming": suite,
    }).status_code == 200
    reply = client.post(base + "/attempts", json={"mode": mode, "source": "print(5)", "version": observed})
    assert reply.status_code == 409
    assert reply.json()["detail"] == "Преподаватель обновил задание. Обновите условие перед повторной отправкой"
    history = client.get(base + "/attempts").json()
    assert history["attempts"] == [] and history["recipient_status"] == "ASSIGNED"
    with TestingSessionLocal() as db:
        assert not db.get(HomeworkRecipient, recipient).submissions
        assert not dispatch_one(db, lambda _: pytest.fail("A rejected attempt became dispatchable"))


def test_student_attempt_requires_observed_version(programming):
    _, recipient, _ = programming
    base = f"/api/student/homework/{recipient}/programming"
    assert client.post(base + "/attempts", json={"mode": "full", "source": "print(5)"}).status_code == 422
    assert client.get(base + "/attempts").json()["attempts"] == []


def test_function_upload_is_wrapped_only_for_its_version(programming):
    homework, recipient, suite = programming
    base = f"/api/student/homework/{recipient}/programming"
    edit = f"/api/homework/{homework}"
    first = submit(recipient, "examples")
    suite.update(function_name="delivery_stats", tests=[
        {"number": 1, "public": True, "stdin": "[18,35]", "expected": "(2, 26.5, 1)"},
        {"number": 2, "public": False, "stdin": "[]", "expected": "(0, 0, 0)"},
    ])
    assert client.patch(edit, json={"programming": suite}).status_code == 200
    assert client.get(base).json()["function_name"] == "delivery_stats"
    code = "def delivery_stats(times):\n    return (len(times), sum(times)/len(times), 1)"
    response = client.post(base + "/attempts", json={"source": code, "version": 2, "mode": "examples"})
    assert response.status_code == 202
    with TestingSessionLocal() as db:
        assert claim(db, first)[2] == "print(5)"
        attempt_id = response.json()["id"]
        _, _, source, tests = claim(db, attempt_id)
        assert db.get(Attempt, attempt_id).source == code
        assert source.startswith(code) and "delivery_stats" in source[len(code):]
        assert [test.stdin for test in tests] == ["[18,35]"]


@pytest.mark.parametrize("name", ["class", "x()", "a.b", "f;print(1)", "a b", "1f"])
def test_function_name_must_be_an_identifier(name):
    from app.programming.schemas import TestSuiteInput

    with pytest.raises(ValueError, match="имя функции"):
        TestSuiteInput(function_name=name, tests=[dict(number=1, public=True, stdin="[]", expected="0")])


def test_function_input_must_be_one_json_argument():
    from app.programming.schemas import TestSuiteInput

    with pytest.raises(ValueError, match="JSON"):
        TestSuiteInput(function_name="solve", tests=[dict(number=1, public=True, stdin="3 4", expected="7")])


