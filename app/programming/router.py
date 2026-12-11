from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import ValidationError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.auth import get_current_student, get_current_teacher
from app.core.config import settings
from app.core.database import get_db
from app.homework.service import recipient_status, student_recipient, teacher_homework, teacher_recipient
from app.models import Student, User
from app.programming.http import bounded_json
from app.programming.schemas import MAX_SOURCE_BYTES, AttemptInput
from app.programming.service import (
    attempt_counts, attempt_view, can_review_programming, latest_full_attempt, latest_suite,
    list_attempts, new_attempt, read_attempt, suite_view,
)

def private_response(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(prefix="/api", dependencies=[Depends(private_response)])


def programming_only(item):
    if item is None or item.homework.kind != "programming":
        raise HTTPException(404, "Задача по программированию не найдена")
    return item


@router.get("/homework/{homework_id}/programming")
def teacher_suite(homework_id: int, db: Session = Depends(get_db),
                  teacher: User = Depends(get_current_teacher)):
    item = teacher_homework(db, teacher.id, homework_id)
    if item is None or item.kind != "programming":
        raise HTTPException(404, "Задача по программированию не найдена")
    return suite_view(latest_suite(db, item.id), teacher=True)


@router.get("/student/homework/{recipient_id}/programming")
def student_suite(recipient_id: int, db: Session = Depends(get_db),
                  student: Student = Depends(get_current_student)):
    item = programming_only(student_recipient(db, student.id, recipient_id))
    suite = latest_suite(db, item.homework_id)
    return {
        **suite_view(suite),
        "description": suite.description if suite.description is not None else item.homework.description,
        "can_submit": settings.programming_available and item.status != "COMPLETED",
        "completed": item.status == "COMPLETED",
    }


@router.post("/student/homework/{recipient_id}/programming/attempts", status_code=202)
async def submit_program(request: Request, recipient_id: int, db: Session = Depends(get_db),
                         student: Student = Depends(get_current_student)):
    item = programming_only(student_recipient(db, student.id, recipient_id))
    if not settings.programming_available:
        raise HTTPException(503, "Автоматическая проверка отключена")
    try:
        data = AttemptInput.model_validate(await bounded_json(request, 6 * MAX_SOURCE_BYTES + 512))
        attempt = await run_in_threadpool(new_attempt, db, item, data)
    except ValidationError:
        raise HTTPException(422, "Укажите версию задания, режим проверки и код UTF-8 объёмом до 64 КиБ") from None
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    return attempt_view(attempt)


def history(db, recipient, before, *, teacher=False, mode=None):
    rows = list_attempts(db, recipient.id, before, mode)
    attempts = rows[:20]
    status, label = recipient_status(recipient)
    return {
        "recipient_status": status,
        "recipient_label": label,
        "attempts": [attempt_view(attempt, teacher=teacher) for attempt in attempts],
        "next": attempts[-1].id if len(rows) > 20 else None,
    }


def result(db, recipient_id, attempt_id, *, teacher=False):
    attempt = read_attempt(db, recipient_id, attempt_id)
    if attempt is None:
        raise HTTPException(404, "Попытка не найдена")
    return attempt_view(attempt, details=True, teacher=teacher)


@router.get("/student/homework/{recipient_id}/programming/attempts")
def student_history(recipient_id: int, before: str | None = None, db: Session = Depends(get_db),
                    student: Student = Depends(get_current_student)):
    recipient = programming_only(student_recipient(db, student.id, recipient_id))
    return history(db, recipient, before)


@router.get("/student/homework/{recipient_id}/programming/attempts/{attempt_id}")
def student_result(recipient_id: int, attempt_id: str, db: Session = Depends(get_db),
                   student: Student = Depends(get_current_student)):
    programming_only(student_recipient(db, student.id, recipient_id))
    return result(db, recipient_id, attempt_id)


@router.get("/homework-recipients/{recipient_id}/programming/attempts")
def teacher_history(recipient_id: int, before: str | None = None,
                    mode: Literal["full", "examples"] | None = None,
                    db: Session = Depends(get_db), teacher: User = Depends(get_current_teacher)):
    recipient = programming_only(teacher_recipient(db, teacher.id, recipient_id))
    target = latest_full_attempt(db, recipient.id)
    return {
        **history(db, recipient, before, teacher=True, mode=mode),
        "counts": attempt_counts(db, recipient.id),
        "latest_solution": attempt_view(target, teacher=True) if target else None,
        "review_available": can_review_programming(db, recipient, target),
    }


@router.get("/homework-recipients/{recipient_id}/programming/attempts/{attempt_id}")
def teacher_result(recipient_id: int, attempt_id: str, db: Session = Depends(get_db),
                   teacher: User = Depends(get_current_teacher)):
    programming_only(teacher_recipient(db, teacher.id, recipient_id))
    return result(db, recipient_id, attempt_id, teacher=True)


@router.get("/homework-recipients/{recipient_id}/programming/attempts/{attempt_id}/source")
def teacher_source(recipient_id: int, attempt_id: str, db: Session = Depends(get_db),
                   teacher: User = Depends(get_current_teacher)):
    programming_only(teacher_recipient(db, teacher.id, recipient_id))
    attempt = read_attempt(db, recipient_id, attempt_id)
    if attempt is None:
        raise HTTPException(404, "Попытка не найдена")
    return Response(
        content=attempt.source,
        media_type="text/x-python",
        headers={
            "Content-Disposition": 'attachment; filename="solution.py"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
