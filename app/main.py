import asyncio
import logging
import mimetypes
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, status
from fastapi.staticfiles import StaticFiles

from app.auth.router import router as auth_router
from app.core.config import settings
from app.core.database import SessionLocal, get_db
from app.core.runtime_diagnostics import runtime_info
from app.schedule.recurrence import reconcile_all_enabled_schedules
from app.programming.router import router as programming_router
from app.students.router import router as students_router
from app.student.router import router as student_router
from app.web.router import router as web_router
from app.web.templating import STATIC_DIR

if not logging.getLogger().handlers:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

logger = logging.getLogger("tutorflow.runtime")
logger.setLevel(logging.INFO)

mimetypes.add_type("image/webp", ".webp")
mimetypes.add_type("application/javascript", ".js")

@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    info = runtime_info(settings.app_name, settings.app_env)
    logger.info(
        "application_start environment=%s version=%s git_sha=%s",
        info["environment"],
        info["version"],
        info["git_sha"],
    )
    repeat_worker: asyncio.Task[None] | None = None
    if settings.app_env != "test" and get_db not in _app.dependency_overrides:
        repeat_worker = asyncio.create_task(_weekly_repeat_worker(), name="weekly-repeat-reconciler")
    try:
        yield
    finally:
        if repeat_worker is not None:
            repeat_worker.cancel()
            try:
                await repeat_worker
            except asyncio.CancelledError:
                pass
        logger.info(
            "application_stop version=%s git_sha=%s",
            info["version"],
            info["git_sha"],
        )


async def _weekly_repeat_worker() -> None:
    while True:
        try:
            result = await asyncio.to_thread(reconcile_all_enabled_schedules, SessionLocal)
            if result.failures:
                logger.warning("weekly_schedule_reconciliation_failures=%s", result.failures)
        except Exception as error:
            logger.error("weekly_schedule_reconciliation_failed error_type=%s", type(error).__name__)
        await asyncio.sleep(60 * 60)


app = FastAPI(title=settings.app_name, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
app.include_router(auth_router)
app.include_router(students_router)
app.include_router(student_router)
app.include_router(web_router)
app.include_router(programming_router)


@app.get("/health", status_code=status.HTTP_200_OK)
def health() -> dict[str, str]:
    return {"status": "ok"}
