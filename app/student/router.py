from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.auth import get_current_student, get_current_user, linked_student
from app.core.database import get_db
from app.models import Student, User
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
