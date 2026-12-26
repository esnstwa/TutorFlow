from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal
from urllib.parse import unquote
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from app.core.auth import authenticated_destination, get_current_student, get_current_teacher, get_current_user, get_student_for_page, optional_current_user
from app.core.database import get_db
from app.programming.http import bounded_json
from app.programming.schemas import TestSuiteInput
from app.programming.service import add_suite, assignment_attempt_summaries, latest_suite, statement_view, suite_view
from app.homework.schemas import HomeworkCreate, HomeworkReviewCreate, HomeworkSubmissionCreate
from app.homework.service import (
    create_homework,
    homework_dict,
    local_aware,
    recipient_dict,
    review_homework,
    search_students,
    student_recipient,
    student_recipients,
    submit_homework,
    teacher_homework,
    teacher_homeworks,
    teacher_recipient,
)

from app.materials import (accessible_file, delete_stored_material, download_response, file_metadata,
                           persist_upload, upload_headers, upload_targets)
from app.models import Conversation, FileResource, Homework, HomeworkRecipient, HomeworkSubmission, Lesson, Student, User
from app.schedule.recurrence import (
    TemplateSourceConflict,
    calendar_preferences,
    copy_schedule_to_future_weeks,
    lock_schedule_writes,
    mark_occurrence_deleted,
    reconcile_weekly_repeats,
    save_display_range,
    set_weekly_repeat,
)
from app.schedule.preferences import CalendarPreferencesPatch, WeeklyRepeatPatch, WeeklyScheduleCopy
from app.services import (
    assignment_dict,
    cabinet_data,
    calendar_events,
    create_entity,
    file_dict,
    ensure_lesson_slot,
    lesson_dict,
    lesson_material_labels,
    lesson_values,
    local_datetime,
    material_from_label,
    scoped_assignment,
    scoped_lesson,
    scoped_student,
    scoped_submission,
    student_dict,
    student_directory,
    submission_dict,
)
from app.storage import FileStorageError, restore_staged_file, store_stream
from app.student.assignments import workspace_context
from app.student.attachment_storage import store_student_attachment
from app.student.attachment_upload import StudentAttachmentPersistence
from app.web.navigation import TEACHER_NAVIGATION, get_auth_navigation
from app.web.templating import templates

router = APIRouter()
MOSCOW = ZoneInfo("Europe/Moscow")


def payload_dict(request_payload: Any) -> dict[str, Any]:
    if not isinstance(request_payload, dict):
        raise ValueError("Некорректные данные")
    return request_payload


def commit_or_422(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(status_code=422, detail="Данные нарушают ограничения") from error


def render_teacher(request: Request, template: str, *, section: str, db: Session, teacher: User, **context: Any):
    data = cabinet_data(db, teacher)
    data.update(context)
    data.update({"active_section": section, "teacher_navigation": TEACHER_NAVIGATION})
    return templates.TemplateResponse(request=request, name=template, context=data)


def render_student_assignments(request: Request, db: Session, student: Student, recipient_id: int | None = None):
    context = workspace_context(student_recipients(db, student.id), recipient_id)
    if recipient_id is not None and context["recipient"] is None:
        raise HTTPException(status_code=404, detail="Задание не найдено")
    return templates.TemplateResponse(
        request=request, name="pages/student_homeworks.html",
        context={"student": student_dict(student), **context}, headers={"Cache-Control": "no-store"},
    )


@router.get("/dashboard", response_class=HTMLResponse, name="dashboard")
def dashboard(request: Request, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    return render_teacher(request, "pages/dashboard.html", section="dashboard", db=db, teacher=teacher)


@router.get("/schedule", response_class=HTMLResponse, name="schedule")
def schedule(request: Request, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    reconcile_weekly_repeats(db, teacher.id)
    db.commit()
    return render_teacher(
        request,
        "pages/schedule.html",
        section="schedule",
        db=db,
        teacher=teacher,
        calendar_events=calendar_events(db, teacher),
        calendar_preferences=calendar_preferences(db, teacher.id),
    )


@router.get("/api/schedule/preferences")
def get_schedule_preferences(db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    return {"ok": True, "preferences": calendar_preferences(db, teacher.id)}


@router.patch("/api/schedule/preferences")
def patch_schedule_preferences(
    payload: CalendarPreferencesPatch,
    db: Session = Depends(get_db),
    teacher: User = Depends(get_current_teacher),
):
    try:
        preferences = save_display_range(
            db,
            teacher.id,
            display_start_minute=payload.display_start_minute,
            display_end_minute=payload.display_end_minute,
        )
        commit_or_422(db)
    except ValueError as error:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(error)) from error
    return {"ok": True, "preferences": preferences}


@router.put("/api/schedule/repeat")
def put_schedule_repeat(
    payload: WeeklyRepeatPatch,
    db: Session = Depends(get_db),
    teacher: User = Depends(get_current_teacher),
):
    try:
        preferences = set_weekly_repeat(
            db,
            teacher.id,
            enabled=payload.enabled,
            source_week_start=payload.source_week_start,
            replace_source=payload.replace_source,
        )
        reconciliation = reconcile_weekly_repeats(db, teacher.id) if payload.enabled else None
        commit_or_422(db)
    except TemplateSourceConflict as error:
        db.rollback()
        return JSONResponse(
            {
                "ok": False,
                "error": str(error),
                "requires_replace": True,
                "current_source_week": error.current_source_week.isoformat(),
            },
            status_code=409,
        )
    except OverflowError:
        db.rollback()
        return JSONResponse({"ok": False, "error": "Выбранный период выходит за допустимые даты"}, status_code=422)
    except ValueError as error:
        db.rollback()
        return JSONResponse({"ok": False, "error": str(error)}, status_code=422)
    return {
        "ok": True,
        "preferences": preferences,
        "created_occurrences": reconciliation.created if reconciliation else 0,
        "skipped_occurrences": reconciliation.skipped if reconciliation else 0,
    }


@router.post("/api/schedule/copy-week")
def post_schedule_copy(
    payload: WeeklyScheduleCopy,
    db: Session = Depends(get_db),
    teacher: User = Depends(get_current_teacher),
):
    try:
        result = copy_schedule_to_future_weeks(
            db,
            teacher.id,
            source_week_start=payload.source_week_start,
            weeks=payload.weeks,
        )
        commit_or_422(db)
    except OverflowError:
        db.rollback()
        return JSONResponse({"ok": False, "error": "Выбранный период выходит за допустимые даты"}, status_code=422)
    except ValueError as error:
        db.rollback()
        return JSONResponse({"ok": False, "error": str(error)}, status_code=422)
    return {
        "ok": True,
        "source_week_start": payload.source_week_start.isoformat(),
        "weeks": payload.weeks,
        "created_occurrences": result.created,
        "skipped_occurrences": result.skipped,
        "skipped_past": result.skipped_past,
    }


@router.get("/students", response_class=HTMLResponse, name="students")
def students(
    request: Request,
    q: str = Query("", max_length=200),
    subject: str = Query("", max_length=120),
    archived: Literal["active", "archived", "all"] = Query("active"),
    db: Session = Depends(get_db),
    teacher: User = Depends(get_current_teacher),
):
    directory = student_directory(db, teacher, q, subject, archived)
    return render_teacher(request, "pages/students.html", section="students", db=db, teacher=teacher, **directory)


@router.get("/students/{student_id}", response_class=HTMLResponse, name="student_profile")
def student_profile(request: Request, student_id: int, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    item = scoped_student(db, teacher.id, student_id)
    if not item:
        raise HTTPException(status_code=404, detail="Ученик не найден")
    data = cabinet_data(db, teacher)
    rows = [
        {**recipient, "title": work["title"], "due": work["due"], "assignment_id": work["id"]}
        for work in data["assignments"] for recipient in work["recipients"]
        if recipient["student"]["id"] == item.id
    ]
    completed = sum(row["status_value"] == "COMPLETED" for row in rows)
    lessons = [lesson for lesson in data["lessons"] if lesson["student_id"] == item.id]
    return templates.TemplateResponse(
        request=request, name="pages/student_profile.html", headers={"Cache-Control": "private, no-store"},
        context={**data, "active_section": "students", "teacher_navigation": TEACHER_NAVIGATION,
                 "student": student_dict(item), "student_assignments": rows, "student_lessons": lessons,
                 "completed": completed, "progress": round(100 * completed / len(rows)) if rows else 0,
                 "held": sum(lesson["status"].startswith("completed_") for lesson in lessons)},
    )


@router.get("/assignments", response_class=HTMLResponse, name="assignments")
def assignments(request: Request, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    rows = [homework_dict(item) for item in teacher_homeworks(db, teacher.id)]
    return render_teacher(request, "pages/assignments.html", section="assignments", db=db, teacher=teacher, assignments=rows)


@router.get("/assignments/{assignment_id}", response_class=HTMLResponse, name="assignment")
def assignment(request: Request, assignment_id: int, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    item = scoped_assignment(db, teacher.id, assignment_id)
    if not item:
        raise HTTPException(status_code=404, detail="Задание не найдено")
    assignment = homework_dict(item)
    for recipient in assignment["recipients"]:
        submitted = recipient["submitted_at"]
        if submitted:
            recipient["submitted_local"] = datetime.fromisoformat(submitted).astimezone(MOSCOW).strftime(
                "%d.%m.%Y %H:%M",
            ).split()
    suite = None
    summaries = {}
    if item.kind == "programming":
        active = latest_suite(db, item.id)
        suite = {**statement_view(active), "count": len(active.tests), "public": suite_view(active)["tests"]}
        summaries = assignment_attempt_summaries(db, item.id)
    response = render_teacher(request, "pages/assignment.html", section="assignments", db=db, teacher=teacher,
                              assignment=assignment, suite=suite, attempt_summaries=summaries)
    response.headers["Cache-Control"] = "private, no-store"
    return response


@router.get("/materials", response_class=HTMLResponse, name="materials")
def materials(request: Request, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    return render_teacher(request, "pages/materials.html", section="materials", db=db, teacher=teacher)


@router.get("/lessons/{lesson_id}", response_class=HTMLResponse, name="lesson")
def lesson(request: Request, lesson_id: int, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    item = scoped_lesson(db, teacher.id, lesson_id)
    if not item:
        raise HTTPException(status_code=404, detail="Занятие не найдено")
    return render_teacher(request, "pages/lesson.html", section="schedule", db=db, teacher=teacher, lesson=lesson_dict(item))


class TeacherSettings(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(max_length=100)


@router.patch("/api/teacher/settings")
def update_teacher_settings(data: TeacherSettings, db: Session = Depends(get_db),
                            teacher: User = Depends(get_current_teacher)):
    teacher.first_name = data.first_name
    teacher.last_name = data.last_name
    commit_or_422(db)
    return {"ok": True}


@router.get("/settings", response_class=HTMLResponse, name="settings")
def settings_page(request: Request, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    return render_teacher(request, "pages/settings.html", section="settings", db=db, teacher=teacher)


@router.get("/notifications", response_class=HTMLResponse, name="notifications")
def notifications(request: Request, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    return render_teacher(request, "pages/notifications.html", section="notifications", db=db, teacher=teacher)


def render_homework_review(request: Request, db: Session, teacher: User, item: HomeworkRecipient):
    row = submission_dict(item)
    if item.homework.kind == "programming":
        row["statement"] = statement_view(latest_suite(db, item.homework_id))
    response = render_teacher(request, "pages/submission.html", section="assignments",
                              db=db, teacher=teacher, submission=row)
    response.headers["Cache-Control"] = "private, no-store"
    return response


@router.get("/submissions/{submission_id}", response_class=HTMLResponse, name="submission")
def submission(request: Request, submission_id: int, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    item = scoped_submission(db, teacher.id, submission_id)
    if not item:
        legacy_submission = db.get(HomeworkSubmission, submission_id)
        if legacy_submission:
            item = teacher_recipient(db, teacher.id, legacy_submission.homework_recipient_id)
    if not item:
        raise HTTPException(status_code=404, detail="Работа не найдена")
    return render_homework_review(request, db, teacher, item)


@router.get("/homework-recipients/{recipient_id}", response_class=HTMLResponse, name="homework_recipient")
def homework_recipient_page(request: Request, recipient_id: int, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    item = teacher_recipient(db, teacher.id, recipient_id)
    if not item:
        raise HTTPException(status_code=404, detail="Работа не найдена")
    return render_homework_review(request, db, teacher, item)


@router.get("/student/homework", response_class=HTMLResponse, name="student_homework_list")
def student_homework_list(request: Request, db: Session = Depends(get_db), student: Student = Depends(get_student_for_page)):
    return render_student_assignments(request, db, student)


@router.get("/student/homework/{recipient_id}", response_class=HTMLResponse, name="student_homework")
def student_homework_page(request: Request, recipient_id: int, db: Session = Depends(get_db), student: Student = Depends(get_student_for_page)):
    return render_student_assignments(request, db, student, recipient_id)


@router.get("/messages/{dialog_id}", response_class=HTMLResponse, name="dialog")
def dialog(request: Request, dialog_id: int, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    item = db.scalar(select(Conversation).options(selectinload(Conversation.student), selectinload(Conversation.messages)).where(Conversation.id == dialog_id, Conversation.teacher_id == teacher.id))
    if not item:
        raise HTTPException(status_code=404, detail="Диалог не найден")
    student = student_dict(item.student)
    result = {"id": item.id, "student_id": item.student_id, "student": student, "messages": [{"author": teacher.first_name if message.author_role == "teacher" else student["first_name"], "text": message.body, "time": message.sent_at.astimezone(MOSCOW).strftime("%H:%M")} for message in sorted(item.messages, key=lambda row: row.sent_at)]}
    return render_teacher(request, "pages/dialog.html", section="notifications", db=db, teacher=teacher, dialog=result)


@router.get("/profile", response_class=HTMLResponse, name="teacher_profile")
def teacher_profile(request: Request, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    return render_teacher(request, "pages/profile.html", section="profile", db=db, teacher=teacher)


@router.post("/api/mock/{kind}", response_class=JSONResponse, name="create_mock_entity")
async def create_compatible_entity(request: Request, kind: str, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    try:
        payload = payload_dict(await request.json())
        if any(not str(value).strip() for value in payload.values()):
            raise ValueError("Заполните все поля")
        entity = create_entity(db, teacher, kind, payload)
        commit_or_422(db)
    except (KeyError, TypeError, ValueError) as error:
        db.rollback()
        return JSONResponse({"ok": False, "error": str(error)}, status_code=422)
    return {"ok": True, "entity": entity}


@router.post("/api/lessons/{lesson_id}/reschedule", response_class=JSONResponse)
@router.post("/api/mock/lessons/{lesson_id}/reschedule", response_class=JSONResponse, name="reschedule_mock_lesson")
async def reschedule(request: Request, lesson_id: int, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    try:
        payload = payload_dict(await request.json())
        lock_schedule_writes(db, teacher.id)
        item = scoped_lesson(db, teacher.id, lesson_id)
        if not item:
            raise ValueError("Занятие не найдено")
        duration = item.end_at - item.start_at
        start_at = local_datetime(str(payload["date"]), str(payload["start"]))
        try:
            end_at = start_at + duration
        except OverflowError as error:
            raise ValueError("Окончание занятия выходит за допустимый диапазон дат") from error
        ensure_lesson_slot(db, teacher.id, start_at, end_at, status=item.status, exclude_id=item.id)
        item.start_at, item.end_at = start_at, end_at
        commit_or_422(db)
        db.refresh(item)
        result = lesson_dict(scoped_lesson(db, teacher.id, item.id))
    except (KeyError, TypeError, ValueError) as error:
        db.rollback()
        return JSONResponse({"ok": False, "error": str(error)}, status_code=422)
    return {"ok": True, "lesson": result}


@router.patch("/api/lessons/{lesson_id}", response_class=JSONResponse)
@router.patch("/api/mock/lessons/{lesson_id}", response_class=JSONResponse, name="update_mock_lesson")
async def update_compatible_lesson(request: Request, lesson_id: int, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    try:
        payload = payload_dict(await request.json())
        lock_schedule_writes(db, teacher.id)
        item = scoped_lesson(db, teacher.id, lesson_id)
        if not item:
            raise ValueError("Занятие не найдено")
        values = lesson_values(db, teacher, payload, item=item)
        material_labels = lesson_material_labels(payload)
        for field, value in values.items():
            setattr(item, field, value)
        if "materials" in payload:
            item.materials = [material_from_label(db, teacher, label) for label in material_labels]
        commit_or_422(db)
        result = lesson_dict(scoped_lesson(db, teacher.id, lesson_id))
    except (TypeError, ValueError) as error:
        db.rollback()
        return JSONResponse({"ok": False, "error": str(error)}, status_code=422)
    return {"ok": True, "lesson": result}


@router.delete("/api/lessons/{lesson_id}", response_class=JSONResponse)
@router.delete("/api/mock/lessons/{lesson_id}", response_class=JSONResponse, name="delete_mock_lesson")
def delete_compatible_lesson(lesson_id: int, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    lock_schedule_writes(db, teacher.id)
    item = scoped_lesson(db, teacher.id, lesson_id)
    if not item:
        return JSONResponse({"ok": False, "error": "Занятие не найдено"}, status_code=404)
    mark_occurrence_deleted(db, teacher.id, item.id)
    db.delete(item)
    db.commit()
    return {"ok": True}


@router.get("/api/students")
def list_students(db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    rows = db.scalars(select(Student).options(selectinload(Student.user)).where(Student.teacher_id == teacher.id).order_by(Student.id))
    return {"ok": True, "students": [student_dict(item) for item in rows]}


@router.get("/api/students/search")
def search_students_api(q: str = Query("", max_length=120), db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    return {"ok": True, "students": [student_dict(item) for item in search_students(db, teacher.id, q)]}


@router.get("/api/students/{student_id}")
def get_student_api(student_id: int, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    item = scoped_student(db, teacher.id, student_id)
    if not item:
        raise HTTPException(status_code=404, detail="Ученик не найден")
    return {"ok": True, "student": student_dict(item)}


@router.post("/api/students")
async def create_student(request: Request, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    try:
        payload = payload_dict(await request.json())
        entity = create_entity(db, teacher, "student", payload)
        commit_or_422(db)
    except (KeyError, ValueError) as error:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(error)) from error
    return {"ok": True, "student": entity}


@router.patch("/api/students/{student_id}")
async def update_student(request: Request, student_id: int, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    item = scoped_student(db, teacher.id, student_id)
    if not item:
        raise HTTPException(status_code=404, detail="Ученик не найден")
    from app.students.schemas import validated_fields
    from sqlalchemy import update
    from app.models import utc_now
    from app.students.models import StudentInvitation
    if item.archived_at is not None:
        raise HTTPException(409, "Ученик в архиве. Сначала восстановите карточку.")
    try:
        fields = validated_fields(payload_dict(await request.json()), partial=True)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    # Serialize changes with archive/invite, then refresh stale session state.
    changed = db.execute(update(Student).where(
        Student.id == item.id, Student.teacher_id == teacher.id, Student.archived_at.is_(None),
    ).values(updated_at=Student.updated_at).execution_options(synchronize_session=False))
    if changed.rowcount != 1:
        db.rollback()
        raise HTTPException(409, "Ученик в архиве. Сначала восстановите карточку.")
    db.refresh(item)
    email_changed = "email" in fields and fields["email"] != item.email
    for field, value in fields.items():
        setattr(item, field, value)
    if email_changed:
        db.execute(update(StudentInvitation).where(StudentInvitation.student_id == item.id, StudentInvitation.consumed_at.is_(None), StudentInvitation.revoked_at.is_(None)).values(revoked_at=utc_now()))
    commit_or_422(db)
    db.refresh(item)
    return {"ok": True, "student": student_dict(item)}


@router.delete("/api/students/{student_id}")
def delete_student(student_id: int, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    item = scoped_student(db, teacher.id, student_id)
    if not item:
        raise HTTPException(status_code=404, detail="Ученик не найден")
    from app.students.service import archive_student
    archive_student(db, item)
    return {"ok": True, "student": student_dict(item)}


@router.get("/api/lessons")
def list_lessons(date_from: date | None = Query(None), date_to: date | None = Query(None), db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    reconcile_weekly_repeats(db, teacher.id)
    db.commit()
    return {"ok": True, "lessons": [item["lesson"] for item in calendar_events(db, teacher, date_from=date_from, date_to=date_to) if item["type"] == "lessons"]}


@router.get("/api/lessons/{lesson_id}")
def get_lesson_api(lesson_id: int, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    item = scoped_lesson(db, teacher.id, lesson_id)
    if not item:
        raise HTTPException(status_code=404, detail="Занятие не найдено")
    return {"ok": True, "lesson": lesson_dict(item)}


@router.post("/api/lessons")
async def create_lesson(request: Request, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    try:
        payload = payload_dict(await request.json())
        entity = create_entity(db, teacher, "lesson", payload)
        commit_or_422(db)
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(error)) from error
    return {"ok": True, "lesson": entity}


@router.get("/api/homework")
@router.get("/api/assignments")
def list_homework_api(status: str | None = Query(None), q: str = Query("", max_length=200), db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    rows = [homework_dict(item) for item in teacher_homeworks(db, teacher.id)]
    needle = q.strip().casefold()
    if needle:
        rows = [row for row in rows if needle in f"{row['title']} {row['description']}".casefold()]
    if status == "waiting":
        rows = [row for row in rows if row["counts"]["ASSIGNED"] or row["counts"]["REVISION_REQUIRED"] or row["counts"]["OVERDUE"]]
    elif status == "review":
        rows = [row for row in rows if row["counts"]["SUBMITTED"]]
    elif status == "completed":
        rows = [row for row in rows if row["recipient_count"] and row["counts"]["COMPLETED"] == row["recipient_count"]]
    return {"ok": True, "homeworks": rows, "assignments": rows}


@router.get("/api/homework/{homework_id}")
@router.get("/api/assignments/{homework_id}")
def get_homework_api(homework_id: int, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    item = teacher_homework(db, teacher.id, homework_id)
    if not item:
        raise HTTPException(status_code=404, detail="Задание не найдено")
    row = homework_dict(item)
    return {"ok": True, "homework": row, "assignment": row}


@router.get("/api/homework/{homework_id}/recipients")
def list_homework_recipients(homework_id: int, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    item = teacher_homework(db, teacher.id, homework_id)
    if not item:
        raise HTTPException(status_code=404, detail="Задание не найдено")
    return {"ok": True, "recipients": [recipient_dict(row, include_history=True) for row in item.recipients]}


@router.post("/api/homework")
@router.post("/api/assignments")
async def create_homework_api(request: Request, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    try:
        data = HomeworkCreate.model_validate(payload_dict(await bounded_json(request, 4_300_000)))
        item = create_homework(db, teacher, data)
    except (ValidationError, ValueError) as error:
        db.rollback()
        detail = error.errors()[0]["msg"] if isinstance(error, ValidationError) else str(error)
        raise HTTPException(status_code=422, detail=detail) from error
    row = homework_dict(item)
    return {"ok": True, "homework": row, "assignment": row}


@router.patch("/api/homework/{homework_id}")
@router.patch("/api/assignments/{homework_id}")
async def update_homework_api(request: Request, homework_id: int, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    item = teacher_homework(db, teacher.id, homework_id)
    if not item:
        raise HTTPException(status_code=404, detail="Задание не найдено")
    payload = payload_dict(await bounded_json(request, 4_300_000))
    if payload.get("kind", item.kind) != item.kind:
        raise HTTPException(422, "Тип опубликованного задания изменить нельзя")
    if item.kind == "programming":
        item = db.scalars(
            select(Homework).where(Homework.id == item.id, Homework.teacher_id == teacher.id)
            .with_for_update().execution_options(populate_existing=True)
        ).one_or_none()
        if item is None:
            raise HTTPException(404, "Задание не найдено")
    try:
        data = HomeworkCreate.model_validate({
            "title": payload.get("title", item.title),
            "description": payload.get("description", item.description),
            "due_at": payload.get("due_at", local_aware(item.due_at)),
            "recipient_ids": [recipient.student_id for recipient in item.recipients],
            "attachment_ids": [attachment.id for attachment in item.attachments],
        })
        if item.kind == "programming" and not data.description:
            raise ValueError("Укажите условие задачи")
        updated_suite = None
        if "programming" in payload:
            if item.kind != "programming":
                raise ValueError("Тесты доступны для задач по программированию")
            updated_suite = TestSuiteInput.model_validate(payload["programming"])
        elif item.kind == "programming" and data.description != item.description:
            previous = suite_view(latest_suite(db, item.id), teacher=True)
            previous.pop("version")
            updated_suite = TestSuiteInput.model_validate(previous)
    except (ValidationError, ValueError) as error:
        detail = error.errors()[0]["msg"] if isinstance(error, ValidationError) else str(error)
        raise HTTPException(422, detail) from error
    item.title = data.title
    item.description = data.description
    item.due_at = local_aware(data.due_at)
    if updated_suite is not None:
        add_suite(db, item, updated_suite)
    commit_or_422(db)
    return {"ok": True, "homework": homework_dict(teacher_homework(db, teacher.id, item.id))}


@router.delete("/api/homework/{homework_id}")
@router.delete("/api/assignments/{homework_id}")
def delete_homework_api(homework_id: int, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    item = teacher_homework(db, teacher.id, homework_id)
    if not item:
        raise HTTPException(status_code=404, detail="Задание не найдено")
    db.delete(item)
    db.commit()
    return {"ok": True}


@router.get("/api/homework-recipients/{recipient_id}")
def get_teacher_recipient_api(recipient_id: int, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    item = teacher_recipient(db, teacher.id, recipient_id)
    if not item:
        raise HTTPException(status_code=404, detail="Работа не найдена")
    row = recipient_dict(item, include_history=True)
    row["homework"] = homework_dict(item.homework, include_recipients=False)
    return {"ok": True, "recipient": row}


@router.post("/api/homework-recipients/{recipient_id}/reviews")
@router.post("/api/submissions/{recipient_id}/reviews")
async def review_homework_api(request: Request, recipient_id: int, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    item = teacher_recipient(db, teacher.id, recipient_id)
    if not item:
        raise HTTPException(status_code=404, detail="Работа не найдена")
    try:
        data = HomeworkReviewCreate.model_validate(payload_dict(await request.json()))
        updated = review_homework(db, teacher, item, data)
    except (ValidationError, ValueError, PermissionError) as error:
        db.rollback()
        detail = error.errors()[0]["msg"] if isinstance(error, ValidationError) else str(error)
        raise HTTPException(status_code=422, detail=detail) from error
    return {"ok": True, "recipient": recipient_dict(updated, include_history=True)}


@router.get("/api/student/homework")
def list_student_homework_api(db: Session = Depends(get_db), student: Student = Depends(get_current_student)):
    rows = []
    for item in student_recipients(db, student.id):
        row = recipient_dict(item)
        row["homework"] = homework_dict(item.homework, include_recipients=False)
        rows.append(row)
    return {"ok": True, "assignments": rows}


@router.get("/api/student/homework/{recipient_id}")
def get_student_homework_api(recipient_id: int, db: Session = Depends(get_db), student: Student = Depends(get_current_student)):
    item = student_recipient(db, student.id, recipient_id)
    if not item:
        raise HTTPException(status_code=404, detail="Задание не найдено")
    row = recipient_dict(item, include_history=True)
    row["homework"] = homework_dict(item.homework, include_recipients=False)
    return {"ok": True, "recipient": row}


@router.post("/api/student/homework/{recipient_id}/submissions")
async def submit_student_homework_api(request: Request, recipient_id: int, db: Session = Depends(get_db), student: Student = Depends(get_current_student)):
    item = student_recipient(db, student.id, recipient_id)
    if not item:
        raise HTTPException(status_code=404, detail="Задание не найдено")
    try:
        data = HomeworkSubmissionCreate.model_validate(payload_dict(await request.json()))
        updated = submit_homework(db, student, item, data)
    except (ValidationError, ValueError, PermissionError) as error:
        db.rollback()
        detail = error.errors()[0]["msg"] if isinstance(error, ValidationError) else str(error)
        raise HTTPException(status_code=422, detail=detail) from error
    return {"ok": True, "recipient": recipient_dict(updated, include_history=True)}


@router.get("/api/files/{file_id}")
def get_file_metadata(file_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return JSONResponse({"ok": True, "file": file_metadata(accessible_file(db, user, file_id))},
                        headers={"Cache-Control": "private, no-store", "Vary": "Cookie"})


@router.get("/api/files/{file_id}/download")
def download_material(file_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return download_response(accessible_file(db, user, file_id))


@router.get("/api/files/{file_id}/preview")
def preview_material(file_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return download_response(accessible_file(db, user, file_id), preview=True)


@router.get("/api/materials")
def list_materials(db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    rows = db.scalars(select(FileResource).where(FileResource.owner_id == teacher.id).order_by(FileResource.id))
    return JSONResponse({"ok": True, "materials": [file_dict(item) for item in rows]},
                        headers={"Cache-Control": "private, no-store", "Vary": "Cookie"})


@router.get("/api/materials/{material_id}")
def get_material_api(material_id: int, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    item = db.scalar(select(FileResource).where(FileResource.id == material_id, FileResource.owner_id == teacher.id))
    if not item:
        raise HTTPException(status_code=404, detail="Материал не найден")
    return JSONResponse({"ok": True, "material": file_dict(item)},
                        headers={"Cache-Control": "private, no-store", "Vary": "Cookie"})


@router.post("/api/materials")
async def create_material(request: Request, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    payload = payload_dict(await request.json())
    if any(payload.get(field) for field in ("path", "storage_path", "stored_name")) or payload.get("size", 0) not in (0, "0", None):
        raise HTTPException(status_code=422, detail="Содержимое файла передаётся только через /api/files/upload")
    item = FileResource(owner_id=teacher.id, original_name=str(payload.get("original_name") or payload.get("title") or "material"), mime_type=payload.get("mime_type"), size=0, title=str(payload.get("title") or payload.get("original_name") or "Материал"), kind=str(payload.get("kind") or payload.get("type") or "Файл"), description=str(payload.get("description", "")), url=payload.get("url"))
    db.add(item)
    commit_or_422(db)
    return {"ok": True, "material": file_dict(item)}


@router.post("/api/files/upload")
async def upload_file(request: Request, lesson_id: int | None = Query(None, gt=0),
                      homework_id: int | None = Query(None, gt=0),
                      db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    original_name, title, kind, expected_size = upload_headers(request)
    await run_in_threadpool(upload_targets, db, teacher.id, lesson_id, homework_id)
    try:
        upload = await store_stream(original_name, request.stream(), declared_mime=request.headers.get("Content-Type"))
    except FileStorageError as error:
        raise HTTPException(status_code=503 if error.status_code >= 500 else error.status_code, detail=error.detail) from None
    item = await run_in_threadpool(persist_upload, db, teacher.id, upload, title=title, kind=kind,
                                   lesson_id=lesson_id, homework_id=homework_id, expected_size=expected_size)
    return {"ok": True, "file": await run_in_threadpool(file_dict, item)}


@router.post("/api/student/files/upload")
async def upload_student_file(request: Request, db: Session = Depends(get_db), student: Student = Depends(get_current_student)):
    owner_id = student.user_id
    if not owner_id:
        raise HTTPException(status_code=422, detail="Профиль ученика не связан с аккаунтом")
    original_name = unquote(request.headers.get("X-Filename", "").strip())
    if not original_name:
        raise HTTPException(status_code=422, detail="Передайте имя файла в X-Filename")
    session_type, bind = type(db), db.get_bind().engine
    db.close()  # Чтение авторизации завершено; соединение нужно вернуть до любого ожидания.
    try:
        upload = await store_student_attachment(
            original_name, request.stream(), mime_type=request.headers.get("Content-Type"),
        )
    except FileStorageError as error:
        raise HTTPException(status_code=503 if error.status_code >= 500 else error.status_code, detail=error.detail) from None
    except ClientDisconnect:
        raise HTTPException(status_code=400, detail="Загрузка вложения прервана") from None
    persistence = StudentAttachmentPersistence(
        session_type, bind, owner_id, upload,
        title=request.headers.get("X-Title", original_name),
        kind=request.headers.get("X-File-Kind", "Файл"),
        serialize=file_dict,
    )
    try:
        payload = await run_in_threadpool(persistence)
    except BaseException:
        persistence.cancel_before_start()
        raise
    return {"ok": True, "file": payload}


@router.patch("/api/materials/{material_id}")
async def update_material(request: Request, material_id: int, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    item = db.scalar(select(FileResource).where(FileResource.id == material_id, FileResource.owner_id == teacher.id))
    if not item:
        raise HTTPException(status_code=404, detail="Материал не найден")
    payload = payload_dict(await request.json())
    for field in ("title", "kind", "description", "url"):
        if field in payload:
            setattr(item, field, str(payload[field]).strip() or None if field == "url" else str(payload[field]).strip())
    commit_or_422(db)
    return {"ok": True, "material": file_dict(item)}


@router.delete("/api/materials/{material_id}")
def delete_material(material_id: int, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    item = db.scalar(select(FileResource).where(FileResource.id == material_id, FileResource.owner_id == teacher.id))
    if not item:
        raise HTTPException(status_code=404, detail="Материал не найден")
    cleanup_pending = delete_stored_material(db, item)
    return {"ok": True, "cleanup_pending": cleanup_pending}


def attachment_owner(db: Session, teacher: User, resource: str, resource_id: int):
    if resource == "lessons":
        return scoped_lesson(db, teacher.id, resource_id), "materials"
    if resource == "assignments":
        return scoped_assignment(db, teacher.id, resource_id), "attachments"
    if resource == "homework":
        return scoped_assignment(db, teacher.id, resource_id), "attachments"
    raise HTTPException(status_code=404, detail="Неизвестный ресурс")


@router.post("/api/{resource}/{resource_id}/materials/{material_id}")
def attach_material(resource: str, resource_id: int, material_id: int, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    owner, attribute = attachment_owner(db, teacher, resource, resource_id)
    material = db.scalar(select(FileResource).where(FileResource.id == material_id, FileResource.owner_id == teacher.id))
    if not owner or not material:
        raise HTTPException(status_code=404, detail="Ресурс или материал не найден")
    collection = getattr(owner, attribute)
    if material not in collection:
        collection.append(material)
    db.commit()
    return {"ok": True}


@router.delete("/api/{resource}/{resource_id}/materials/{material_id}")
def detach_material(resource: str, resource_id: int, material_id: int, db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    owner, attribute = attachment_owner(db, teacher, resource, resource_id)
    material = db.scalar(select(FileResource).where(FileResource.id == material_id, FileResource.owner_id == teacher.id))
    if not owner or not material:
        raise HTTPException(status_code=404, detail="Ресурс или материал не найден")
    collection = getattr(owner, attribute)
    if material in collection:
        collection.remove(material)
    db.commit()
    return {"ok": True}





@router.get("/", response_class=HTMLResponse, name="landing")
def landing(request: Request, user: User | None = Depends(optional_current_user), db: Session = Depends(get_db)):
    return templates.TemplateResponse(
        request=request,
        name="pages/landing.html",
        context={
            "navigation": get_auth_navigation(request),
            "footer_home": authenticated_destination(db, user) if user else str(request.app.url_path_for("landing")),
        },
        headers={"Cache-Control": "private, no-store"},
    )


@router.get("/invite", response_class=HTMLResponse, name="student_invite")
async def student_invite(request: Request, user: User | None = Depends(optional_current_user)):
    return templates.TemplateResponse(request=request, name="pages/invite.html", context={})


@router.get("/login", response_class=HTMLResponse, name="auth_login")
def login(request: Request, user: User | None = Depends(optional_current_user), db: Session = Depends(get_db)):
    if user is not None:
        return RedirectResponse(authenticated_destination(db, user), status_code=303)
    return templates.TemplateResponse(
        request=request,
        name="pages/login.html",
        context={"navigation": get_auth_navigation(request)},
    )


@router.get("/register", response_class=HTMLResponse, name="auth_register")
def register(request: Request, user: User | None = Depends(optional_current_user), db: Session = Depends(get_db)):
    if user is not None:
        return RedirectResponse(authenticated_destination(db, user), status_code=303)
    return templates.TemplateResponse(
        request=request,
        name="pages/register.html",
        context={"navigation": get_auth_navigation(request)},
    )
