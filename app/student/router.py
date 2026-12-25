from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.auth import get_current_student, get_current_user, get_student_for_page, linked_student
from app.core.database import get_db
from app.homework.service import MOSCOW, review_dict, student_recipients
from app.models import Lesson, Student, User
from app.schedule.calendar import localize
from app.student.schemas import Dashboard
from app.student.service import dashboard_data
from app.web.templating import templates

router = APIRouter()
NO_STORE = {"Cache-Control": "no-store"}
UNAVAILABLE = "Не удалось загрузить кабинет. Попробуйте ещё раз."


@router.get("/api/student/dashboard", response_model=Dashboard)
def dashboard_api(response: Response, db: Session = Depends(get_db), student: Student = Depends(get_current_student)):
    response.headers.update(NO_STORE)
    try:
        return dashboard_data(db, student)
    except SQLAlchemyError:
        db.rollback()
        return JSONResponse({"detail": UNAVAILABLE}, status_code=503, headers=NO_STORE)


@router.get("/student", response_class=HTMLResponse, name="student_dashboard")
def dashboard_page(request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if user.role != "student":
        raise HTTPException(status_code=403, detail="Требуется роль ученика")
    context = {"student": {"first_name": user.first_name, "initials": user.first_name[:1].upper()}, "load_error": False}
    status_code = 200
    try:
        student = linked_student(db, user)
        if student is None:
            return RedirectResponse("/student/connect", status_code=303, headers=NO_STORE)
        data = dashboard_data(db, student, page_context=context)
        context.update(student=data.student, dashboard=data)
    except SQLAlchemyError:
        db.rollback()
        context["load_error"] = True
        status_code = 503
    return templates.TemplateResponse(request=request, name="pages/student_dashboard.html", context=context, status_code=status_code, headers=NO_STORE)


@router.get("/student/connect", response_class=HTMLResponse, name="student_connect")
def connect_page(request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if user.role != "student":
        raise HTTPException(status_code=403, detail="Требуется роль ученика")
    if linked_student(db, user) is not None:
        return RedirectResponse("/student", status_code=303, headers=NO_STORE)
    return templates.TemplateResponse(request=request, name="pages/student_connect.html", context={"user": user}, headers=NO_STORE)


def study_page(request, student, section, **context):
    return templates.TemplateResponse(
        request=request, name="pages/student_study.html", headers=NO_STORE,
        context={"student": student, "section": section, **context},
    )


@router.get("/student/schedule", response_class=HTMLResponse)
def student_schedule(request: Request, db: Session = Depends(get_db),
                     student: Student = Depends(get_student_for_page)):
    now = datetime.now(MOSCOW)
    upcoming, past = [], []
    lessons = db.scalars(
        select(Lesson).options(selectinload(Lesson.materials))
        .where(Lesson.teacher_id == student.teacher_id, Lesson.student_id == student.id)
        .order_by(Lesson.start_at, Lesson.id)
    )
    for lesson in lessons:
        start, end = localize(lesson.start_at), localize(lesson.end_at)
        cancelled = lesson.status == "cancelled"
        finished = end <= now or lesson.status.startswith("completed_")
        link = lesson.meeting_url or ""
        (past if finished else upcoming).append({
            "topic": lesson.topic, "subject": lesson.subject, "location": lesson.location,
            "start": start, "end": end, "cancelled": cancelled,
            "meeting": link if link.startswith(("https://", "http://")) and not cancelled and not finished else "",
            "files": [file for file in lesson.materials if file.owner_id == student.teacher_id
                      and file.stored_name and file.storage_path],
        })
    return study_page(request, student, "Расписание", upcoming=upcoming, past=past[::-1])


@router.get("/student/history", response_class=HTMLResponse)
def student_history(request: Request, db: Session = Depends(get_db),
                    student: Student = Depends(get_student_for_page)):
    rows = [
        {**review_dict(review), "title": item.homework.title, "recipient": item.id}
        for item in student_recipients(db, student.id) if item.homework.teacher_id == student.teacher_id
        for review in item.reviews
    ]
    rows.sort(key=lambda row: (datetime.fromisoformat(row["created_at"]), row["id"]), reverse=True)
    return study_page(request, student, "История", reviews=rows)


@router.get("/student/profile", response_class=HTMLResponse)
def student_profile_page(request: Request, student: Student = Depends(get_student_for_page)):
    return study_page(request, student, "Профиль", account=student.user, teacher=student.teacher)
