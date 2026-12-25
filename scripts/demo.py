"""Disposable local presentation with two ordinary authenticated accounts."""
import os
import secrets
import sys
import webbrowser
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import asynccontextmanager


def populate(db, now, password):
    from app.core.security import hash_password
    from app.models import (FileResource, Homework, HomeworkRecipient, HomeworkReview,
                            HomeworkSubmission, Lesson, Message, Student, User)
    from app.seed import seed_dev_data
    from app.storage import store_bytes

    seed_dev_data(db)
    for uid, role in [(1, "teacher"), (2, "student")]:
        user = db.get(User, uid)
        user.email = f"{role}@example.com"
        user.password_hash = hash_password(password)
    db.get(Student, 1).email = "student@example.com"

    def at(day, hour, minute=0):
        return now.replace(hour=hour, minute=minute, second=0, microsecond=0) + timedelta(days=day)

    for lid, day, hour in [(101, -2, 14), (102, 0, 10), (103, 0, 14), (104, -3, 10),
                           (105, 0, 17), (106, 1, 14), (107, 1, 11), (108, 3, 10), (109, 2, 15)]:
        lesson = db.get(Lesson, lid)
        lesson.start_at = at(day, hour)
        lesson.end_at = at(day, hour + 1)
        if lesson.end_at <= now:
            lesson.status = "completed_paid" if lid != 101 else "completed_unpaid"

    for fid, title, body in [
        (301, "Квадратные уравнения", "Решите уравнения и проверьте корни подстановкой.\n"
         "1. x² − 5x + 6 = 0\n2. x² − 9 = 0\n3. x² + 2x + 1 = 0\n4. x² − x = 0\n5. x² + 1 = 0"),
        (302, "Графики линейных функций", "Постройте на одной плоскости графики y = x + 2, "
         "y = −x + 4 и y = 3. Найдите общую точку и запишите её координаты."),
    ]:
        file = db.get(FileResource, fid)
        file.title, file.original_name = title, title + ".txt"
        data = body.encode("utf-8-sig")
        file.stored_name, file.storage_path = store_bytes(file.original_name, data)
        file.size, file.mime_type, file.kind = len(data), "text/plain", "Текст"
    graph = db.get(Homework, 203)
    graph.attachments.append(db.get(FileResource, 302))
    graph.description = "Постройте графики из файла и укажите общую точку."
    db.get(Homework, 202).lesson_id = None
    for hid, days in [(201, 1), (202, -1), (203, 2)]:
        db.get(Homework, hid).due_at = at(days, 20)
    for rid in range(201, 205):
        db.get(HomeworkRecipient, rid).assigned_at = at(-2, 16).astimezone(timezone.utc)
    sent = (now - timedelta(minutes=24)).astimezone(timezone.utc)
    db.get(HomeworkRecipient, 201).submitted_at = sent
    answer = db.get(HomeworkSubmission, 501)
    answer.created_at = answer.updated_at = sent
    answer.comment = "1) 2 и 3. 2) −3 и 3. 3) −1. 4) 0 и 1. 5) Действительных корней нет."
    for msg in db.query(Message):
        msg.sent_at = now - timedelta(minutes=15 - msg.id)
        msg.author_role = "student"
        msg.body = "Можно ещё раз разобрать наклон прямой?" if msg.id == 2 else "Спасибо за материал!"
    for day, title, task, solution, feedback, status in [
        (-7, "Разложение на множители", "Разложите x² − 16.", "(x − 4)(x + 4)",
         "Верно применена разность квадратов.", "COMPLETED"),
        (-4, "Линейное уравнение", "Решите 3x + 6 = 15.", "x = 3",
         "Верно. Попробуйте проверить подстановкой.", "COMPLETED"),
        (-3, "Система уравнений", "x + y = 7, x − y = 1. Найдите x и y.", "x = 4",
         "Допишите значение y и проверьте оба равенства.", "REVISION_REQUIRED"),
    ]:
        stamp = at(day, 12).astimezone(timezone.utc)
        work = Homework(teacher_id=1, title=title, description=task, due_at=at(day + 4, 20),
                        created_at=stamp, updated_at=stamp)
        row = HomeworkRecipient(homework=work, student_id=1, status=status, assigned_at=stamp,
                                submitted_at=stamp + timedelta(hours=1))
        row.submissions.append(HomeworkSubmission(comment=solution, created_at=row.submitted_at))
        checked = stamp + timedelta(hours=2)
        row.reviews.append(HomeworkReview(action=status, teacher_comment=feedback, created_at=checked))
        if status == "COMPLETED":
            row.completed_at = checked
        db.add(row)
    db.commit()


def main():
    if "app.core.database" in sys.modules:
        raise RuntimeError("Start the demo in a separate process.")
    with TemporaryDirectory(prefix="tutorflow-") as directory:
        root = Path(directory)
        os.environ.update(APP_ENV="local", PROGRAMMING_ENABLED="false",
                          DATABASE_URL="sqlite:///" + (root / "demo.db").as_posix(),
                          FILE_STORAGE_PATH=str(root / "uploads"))
        import uvicorn
        from sqlalchemy import event
        from app.core.database import Base, SessionLocal, engine
        from app.main import app
        from app.seed import MOSCOW

        @event.listens_for(engine, "connect")
        def foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")

        try:
            Base.metadata.create_all(engine)
            app.state.demo_password = secrets.token_urlsafe(16)
            with SessionLocal() as db:
                populate(db, datetime.now(MOSCOW), app.state.demo_password)
            if "--no-browser" not in sys.argv:
                import asyncio
                lifespan = app.router.lifespan_context

                @asynccontextmanager
                async def open_demo(application):
                    async with lifespan(application):
                        asyncio.get_running_loop().call_later(
                            0.8, webbrowser.open, "http://127.0.0.1:8765/login")
                        yield

                app.router.lifespan_context = open_demo
            print("TutorFlow Demo  |  http://127.0.0.1:8765/login", flush=True)
            print("Keep this window open. Ctrl+C ends the demo and resets its data.", flush=True)
            uvicorn.run(app, host="127.0.0.1", port=8765, access_log=False)
        finally:
            engine.dispose()


if __name__ == "__main__":
    main()
