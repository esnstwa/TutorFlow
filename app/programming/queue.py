import logging
import signal
from datetime import timedelta, timezone
from threading import Event
from uuid import uuid4

from celery import Celery
from celery.signals import worker_process_init
from kombu.exceptions import OperationalError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import SessionLocal, engine
from app.models import HomeworkRecipient, HomeworkReview, HomeworkSubmission
from app.programming.grading import HttpRunner, Runner, RunnerUnavailable, function_source, grade
from app.programming.models import Attempt
from app.programming.schemas import RUNTIME_VERSION
from app.programming.service import IN_PROGRESS, now

logger = logging.getLogger(__name__)
MAX_RUNS = 3
LEASE_SECONDS = 420
DISPATCH_SECONDS = 120

celery = Celery("tutorflow", broker=settings.programming_redis_url)
celery.conf.update(
    task_default_queue="tutorflow.programming",
    task_ignore_result=True,
    task_serializer="json",
    accept_content=["json"],
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    task_time_limit=350,
    worker_prefetch_multiplier=1,
    broker_connection_timeout=2,
    broker_transport_options={"socket_connect_timeout": 2, "socket_timeout": 2,
                              "retry_on_timeout": False, "visibility_timeout": 600},
)


@worker_process_init.connect
def reset_database_pool(**_):
    engine.dispose(close=False)


def utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def lock_attempt(db: Session, attempt_id: str) -> Attempt | None:
    return db.scalar(select(Attempt).where(Attempt.id == attempt_id).with_for_update())


def claim(db: Session, attempt_id: str):
    attempt = lock_attempt(db, attempt_id)
    timestamp = now()
    if attempt is None or attempt.status not in IN_PROGRESS:
        return None
    if attempt.status == "running" and utc(attempt.available_at) > timestamp:
        return None
    if attempt.runs >= MAX_RUNS:
        attempt.status = "system_error"
        attempt.lease_token = None
        attempt.finished_at = timestamp
        db.commit()
        return None
    attempt.status = "running"
    attempt.runs += 1
    attempt.lease_token = uuid4().hex
    attempt.available_at = timestamp + timedelta(seconds=LEASE_SECONDS)
    tests = [test for test in attempt.suite.tests if test.public or attempt.mode == "full"]
    source = function_source(attempt.source, attempt.suite.function_name)
    job = (attempt.lease_token, attempt.runtime, source, tests)
    db.commit()
    return job


def record_submission(db: Session, attempt: Attempt, timestamp) -> None:
    recipient = db.scalar(
        select(HomeworkRecipient).where(HomeworkRecipient.id == attempt.recipient_id).with_for_update()
    )
    if recipient is None:
        return
    submission = HomeworkSubmission(
        homework_recipient_id=recipient.id, comment="",
        created_at=attempt.created_at, updated_at=timestamp,
    )
    db.add(submission)
    db.flush()
    attempt.submission_id = submission.id
    last_review = db.scalar(
        select(HomeworkReview.created_at).where(HomeworkReview.homework_recipient_id == recipient.id)
        .order_by(HomeworkReview.created_at.desc()).limit(1)
    )
    created = utc(attempt.created_at)
    if recipient.status == "COMPLETED" or (last_review and created <= utc(last_review)):
        return
    recipient.status = "SUBMITTED"
    if recipient.submitted_at is None or created > utc(recipient.submitted_at):
        recipient.submitted_at = created


def process_attempt(sessions, runner: Runner, attempt_id: str) -> None:
    with sessions() as db:
        job = claim(db, attempt_id)
    if job is None:
        return
    token, runtime, source, tests = job
    try:
        if runtime != RUNTIME_VERSION or not tests:
            raise RunnerUnavailable
        verdict = grade(runner, source, tests)
    except RunnerUnavailable:
        verdict = None
    with sessions() as db:
        attempt = lock_attempt(db, attempt_id)
        if attempt is None or attempt.lease_token != token:
            return
        timestamp = now()
        attempt.lease_token = None
        if verdict is not None:
            attempt.status, attempt.score, attempt.results = verdict
            attempt.finished_at = timestamp
            if attempt.mode == "full":
                record_submission(db, attempt, timestamp)
        elif attempt.runs < MAX_RUNS:
            attempt.status = "queued"
            attempt.available_at = timestamp + timedelta(seconds=5 * attempt.runs)
        else:
            attempt.status = "system_error"
            attempt.finished_at = timestamp
        db.commit()


@celery.task(name="tutorflow.programming.check_attempt")
def check_attempt(attempt_id: str) -> None:
    process_attempt(SessionLocal, HttpRunner(settings.programming_runner_url), attempt_id)


def dispatch_one(db: Session, publish) -> bool:
    timestamp = now()
    attempt = db.scalar(
        select(Attempt).where(Attempt.status.in_(IN_PROGRESS), Attempt.available_at <= timestamp)
        .order_by(Attempt.available_at, Attempt.id).limit(1).with_for_update(skip_locked=True)
    )
    if attempt is None:
        return False
    if attempt.status == "running":
        attempt.lease_token = None
        if attempt.runs >= MAX_RUNS:
            attempt.status = "system_error"
            attempt.finished_at = timestamp
            db.commit()
            return True
        attempt.status = "queued"
    publish(attempt.id)
    attempt.available_at = timestamp + timedelta(seconds=DISPATCH_SECONDS)
    db.commit()
    return True


def publish_attempt(attempt_id: str) -> None:
    check_attempt.apply_async(args=[attempt_id], task_id=attempt_id, retry=False, expires=300)


def dispatch_forever() -> None:
    stopping = Event()

    def stop(*_):
        stopping.set()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    while not stopping.is_set():
        try:
            with SessionLocal() as db:
                if dispatch_one(db, publish_attempt):
                    continue
        except (OperationalError, SQLAlchemyError, OSError):
            logger.warning("Не удалось отправить сохранённую проверку в очередь")
        stopping.wait(2)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    dispatch_forever()
