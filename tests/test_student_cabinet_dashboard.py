"""Student cabinet HTTP contract with real sessions and an isolated database."""
from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth.models import AuthSession
from app.auth.sessions import COOKIE_NAME, token_digest
from app.core.database import Base, get_db
from app.main import app
from app.models import Homework, HomeworkRecipient, Lesson, Student, User
from app.homework.service import MOSCOW


@pytest.fixture
def cabinet():
    engine = create_engine("sqlite+pysqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    with sessions() as db:
        teacher = User(email="cabinet-teacher@example.test", password_hash="unusable", first_name="Анна", last_name="Миронова", role="teacher")
        user = User(email="cabinet-student@example.test", password_hash="unusable", first_name="София", last_name="Иванова", role="student")
        outsider = User(email="cabinet-other@example.test", password_hash="unusable", first_name="Мария", role="student")
        unlinked = User(email="cabinet-unlinked@example.test", password_hash="unusable", first_name="Алина", role="student")
        db.add_all([teacher, user, outsider, unlinked]); db.flush()
        student = Student(teacher_id=teacher.id, user_id=user.id, first_name=user.first_name, last_name=user.last_name, grade="10 класс", subject="Математика")
        other = Student(teacher_id=teacher.id, user_id=outsider.id, first_name=outsider.first_name, grade="9 класс", subject="Физика")
        db.add_all([student, other]); db.commit()

        def override_db():
            with sessions() as session:
                yield session

        previous = app.dependency_overrides.get(get_db)
        app.dependency_overrides[get_db] = override_db
        with TestClient(app, base_url="https://testserver", follow_redirects=False) as client:
            def login(account=user):
                raw = token_urlsafe(32)
                db.add(AuthSession(user_id=account.id, token_hash=token_digest(raw), csrf_token=token_urlsafe(32), expires_at=datetime.now(timezone.utc) + timedelta(hours=1)))
                db.commit()
                client.cookies.set(COOKIE_NAME, raw)
                return client

            yield {"client": client, "login": login, "db": db, "teacher": teacher, "user": user, "student": student, "other": other, "outsider": outsider, "unlinked": unlinked}
        if previous is None:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = previous
    engine.dispose()


def test_dashboard_empty_for_linked_student(cabinet):
    response = cabinet["login"]().get("/api/student/dashboard")
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True
    assert data["student"]["first_name"] == "София"
    assert data["teacher"]["name"] == "Анна Миронова"
    assert data["counts"] == {"ASSIGNED": 0, "SUBMITTED": 0, "REVISION_REQUIRED": 0, "COMPLETED": 0, "OVERDUE": 0}
    assert data["total_assignments"] == 0
    assert data["upcoming_lessons"] == data["assignments"] == data["deadlines"] == []
    assert data["next_action"]["url"] == "/student/homework"
    assert response.headers["cache-control"] == "no-store"


def add_homework(cabinet, title, status="ASSIGNED", due=None, student=None):
    item = Homework(teacher_id=cabinet["teacher"].id, title=title, description="Описание", due_at=due)
    recipient = HomeworkRecipient(homework=item, student=student or cabinet["student"], status=status)
    cabinet["db"].add(recipient)
    cabinet["db"].commit()
    return recipient


def add_lesson(cabinet, topic, start, status="scheduled", student=None):
    item = Lesson(teacher_id=cabinet["teacher"].id, student=student or cabinet["student"], topic=topic, subject="Математика", start_at=start, end_at=start + timedelta(hours=1), status=status, location="Онлайн", teacher_note="PRIVATE-TEACHER-NOTE")
    cabinet["db"].add(item)
    cabinet["db"].commit()
    return item


def test_dashboard_aggregates_real_data_and_keeps_other_students_private(cabinet):
    now = datetime.now(MOSCOW)
    add_homework(cabinet, "Просроченное", due=now - timedelta(days=1))
    revision = add_homework(cabinet, "Исправить решение", "REVISION_REQUIRED", now + timedelta(days=2))
    assigned = add_homework(cabinet, "Новые задачи", due=now + timedelta(days=1))
    add_homework(cabinet, "Без срока")
    add_homework(cabinet, "Ждёт проверки", "SUBMITTED", now - timedelta(days=2))
    add_homework(cabinet, "Принято", "COMPLETED", now - timedelta(days=3))
    add_homework(cabinet, "FOREIGN-HOMEWORK", due=now - timedelta(days=4), student=cabinet["other"])
    later = add_lesson(cabinet, "Производные", now + timedelta(days=2))
    first = add_lesson(cabinet, "Тригонометрия", now + timedelta(hours=2))
    add_lesson(cabinet, "Отменённое", now + timedelta(hours=1), "cancelled")
    add_lesson(cabinet, "Прошедшее", now - timedelta(days=1))
    add_lesson(cabinet, "FOREIGN-LESSON", now + timedelta(hours=1), student=cabinet["other"])
    response = cabinet["login"]().get(f"/api/student/dashboard?student_id={cabinet['other'].id}&teacher_id=999")
    assert response.status_code == 200
    data = response.json()
    assert data["counts"] == {"ASSIGNED": 2, "SUBMITTED": 1, "REVISION_REQUIRED": 1, "COMPLETED": 1, "OVERDUE": 1}
    assert data["total_assignments"] == 6
    assert data["active_assignments"] == 4
    assert [row["id"] for row in data["upcoming_lessons"]] == [first.id, later.id]
    assert data["upcoming_lessons"][0]["start_at"].endswith("+03:00")
    assert [row["title"] for row in data["deadlines"]] == ["Просроченное", "Новые задачи", "Исправить решение"]
    assert data["next_action"]["url"] == f"/student/homework/{revision.id}"
    assert any(row["recipient_id"] == assigned.id for row in data["assignments"])
    assert all(value not in response.text for value in ["FOREIGN-", "PRIVATE-TEACHER-NOTE", "teacher_note", "password_hash", "token_hash", "recipient_count", "storage_path"])


@pytest.mark.parametrize("path,anonymous", [("/student", 303), ("/api/student/dashboard", 401)])
def test_dashboard_authentication_and_role_gates(cabinet, path, anonymous):
    client = cabinet["client"]
    response = client.get(path)
    assert response.status_code == anonymous
    if anonymous == 303:
        assert response.headers["location"] == "/login"
    cabinet["login"](cabinet["teacher"])
    assert client.get(path).status_code == 403


def test_unlinked_dashboard_onboarding_does_not_disclose_matching_email_card(cabinet):
    cabinet["other"].email = cabinet["unlinked"].email
    cabinet["db"].commit()
    client = cabinet["login"](cabinet["unlinked"])
    page = client.get("/student")
    assert page.status_code == 303
    assert page.headers["location"] == "/student/connect"
    page = client.get("/student/connect")
    assert page.status_code == 200
    assert "Ссылка-приглашение" in page.text
    assert "Мария" not in page.text and "Физика" not in page.text
    assert client.get("/api/student/dashboard").status_code == 403


def test_dashboard_html_has_shared_navigation_and_safe_content(cabinet):
    add_lesson(cabinet, "<script>secret()</script>", datetime.now(MOSCOW) + timedelta(hours=2))
    page = cabinet["login"]().get("/student")
    assert page.status_code == 200
    assert "София" in page.text
    assert '&lt;script&gt;secret()&lt;/script&gt;' in page.text
    assert '<script>secret()</script>' not in page.text
    assert "PRIVATE-TEACHER-NOTE" not in page.text
    for label in ["Главная", "Расписание", "Задания", "История", "Профиль"]:
        assert label in page.text
    assert 'aria-current="page"' in page.text
    assert page.text.count('aria-disabled="true"') == 3
    assert 'href="/schedule"' not in page.text and 'href="/profile"' not in page.text
    assert 'href="#student-main"' in page.text
    assert 'data-student-refresh' in page.text
    assert page.headers["cache-control"] == "no-store"
    homework = cabinet["client"].get("/student/homework")
    assert homework.status_code == 200
    assert 'href="/student"' in homework.text
    assert 'aria-label="Кабинет ученика"' in homework.text


def test_dashboard_database_error_has_safe_retry_ui(cabinet, monkeypatch):
    from sqlalchemy.exc import SQLAlchemyError
    import app.student.router as student_router

    def unavailable(*args):
        raise SQLAlchemyError("PRIVATE-DATABASE-DETAIL")

    monkeypatch.setattr(student_router, "dashboard_data", unavailable)
    client = cabinet["login"]()
    page = client.get("/student")
    assert page.status_code == 503
    assert "Не удалось загрузить кабинет" in page.text
    assert 'href="/student"' in page.text
    assert "PRIVATE-DATABASE-DETAIL" not in page.text
    response = client.get("/api/student/dashboard")
    assert response.status_code == 503
    assert "PRIVATE-DATABASE-DETAIL" not in response.text


@pytest.mark.parametrize("status,has_lesson,kind", [("ASSIGNED", False, "assignment"), ("SUBMITTED", False, "idle"), ("COMPLETED", True, "lesson"), ("COMPLETED", False, "idle")])
def test_recommendation_has_only_available_destinations(cabinet, status, has_lesson, kind):
    add_homework(cabinet, "Работа", status)
    if has_lesson:
        add_lesson(cabinet, "Занятие", datetime.now(MOSCOW) + timedelta(hours=1))
    client = cabinet["login"]()
    action = client.get("/api/student/dashboard").json()["next_action"]
    assert action["kind"] == kind
    assert client.get(action["url"].split("#")[0]).status_code == 200


def test_limits_do_not_truncate_totals_and_reload_reads_teacher_changes(cabinet):
    now = datetime.now(MOSCOW)
    for i in range(8):
        add_homework(cabinet, f"Задачи {i}", due=now + timedelta(days=i + 1))
        add_lesson(cabinet, f"Занятие {i}", now + timedelta(days=i + 1))
    client = cabinet["login"]()
    data = client.get("/api/student/dashboard").json()
    assert data["total_assignments"] == data["counts"]["ASSIGNED"] == 8
    assert len(data["assignments"]) == len(data["deadlines"]) == 5
    assert len(data["upcoming_lessons"]) == 3
    lesson = cabinet["db"].get(Lesson, data["upcoming_lessons"][0]["id"])
    lesson.topic = "Перенесённая тема"
    lesson.start_at = now + timedelta(hours=1)
    lesson.end_at = now + timedelta(hours=2)
    cabinet["db"].commit()
    assert client.get("/api/student/dashboard").json()["upcoming_lessons"][0]["topic"] == "Перенесённая тема"
    lesson.status = "cancelled"
    cabinet["db"].commit()
    assert lesson.id not in [row["id"] for row in client.get("/api/student/dashboard").json()["upcoming_lessons"]]


def test_sessions_cannot_select_another_student_or_write_dashboard(cabinet):
    add_homework(cabinet, "Only-Sofia")
    add_homework(cabinet, "Only-Maria", student=cabinet["other"])
    client = cabinet["login"](cabinet["outsider"])
    response = client.get(f"/api/student/dashboard?student_id={cabinet['student'].id}")
    assert "Only-Maria" in response.text and "Only-Sofia" not in response.text
    assert "Only-Sofia" not in client.get("/student").text
    for method in ["post", "patch", "delete"]:
        assert getattr(client, method)("/api/student/dashboard").status_code == 405


@pytest.mark.parametrize("due", [
    datetime(2026, 10, 31, 21, 30, tzinfo=timezone.utc),
    datetime(2026, 11, 1, 0, 30, tzinfo=MOSCOW),
])
def test_aware_deadline_display_uses_existing_moscow_contract(cabinet, due):
    from app.student.service import dashboard_data
    recipient = add_homework(cabinet, "UTC deadline", due=due)
    # Keep the aware ORM value, as PostgreSQL does (SQLite reload drops tzinfo).
    recipient.homework.due_at = due
    data = dashboard_data(cabinet["db"], cabinet["student"])
    assert data.assignments[0].due_label == "01.11.2026, 00:30"
    assert data.assignments[0].due_at is not None
    assert data.assignments[0].due_at.utcoffset() == timedelta(hours=3)


def test_archived_student_keeps_access_and_zero_rows_are_truthful(cabinet):
    cabinet["student"].archived_at = datetime.now(timezone.utc)
    cabinet["db"].commit()
    client = cabinet["login"]()
    assert client.get("/api/student/dashboard").status_code == 200
    page = client.get("/student")
    assert "Пока без занятий" in page.text and "Заданий пока нет" in page.text
    assert "Без срочных дедлайнов" in page.text
    assert "<strong>0</strong>" in page.text
