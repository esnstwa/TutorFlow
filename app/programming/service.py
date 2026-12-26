from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models import Homework, HomeworkRecipient
from app.programming.models import Attempt, TestCase, TestSuite
from app.programming.grading import function_source
from app.programming.schemas import MAX_SOURCE_BYTES, RUNTIME_VERSION, AttemptInput, TestSuiteInput

IN_PROGRESS = ("queued", "running")
STALE_VERSION_MESSAGE = "Преподаватель обновил задание. Обновите условие перед повторной отправкой"


def now():
    return datetime.now(timezone.utc)


def latest_suite(db: Session, homework_id: int) -> TestSuite:
    return db.scalars(
        select(TestSuite).where(TestSuite.homework_id == homework_id)
        .order_by(TestSuite.version.desc()).limit(1)
    ).one()


def add_suite(db: Session, homework: Homework, data: TestSuiteInput, *, initial=False) -> None:
    version = 1 if initial else latest_suite(db, homework.id).version + 1
    db.add(TestSuite(
        homework_id=homework.id, version=version, description=homework.description,
        **data.model_dump(exclude={"tests"}),
        tests=[TestCase(**test.model_dump()) for test in data.tests],
    ))


def statement_view(suite: TestSuite) -> dict:
    return {
        "version": suite.version, "language": suite.language,
        "input_format": suite.input_format, "output_format": suite.output_format,
        "constraints": suite.constraints, "function_name": suite.function_name,
    }


def suite_view(suite: TestSuite, *, teacher: bool = False) -> dict:
    return {
        **statement_view(suite),
        "tests": [
            {"number": test.number, "public": test.public,
             "stdin": test.stdin, "expected": test.expected}
            for test in suite.tests if teacher or test.public
        ],
    }


def latest_full_attempt(db: Session, recipient_id: int) -> Attempt | None:
    return db.scalar(
        select(Attempt).where(Attempt.recipient_id == recipient_id, Attempt.mode == "full")
        .order_by(Attempt.created_at.desc(), Attempt.id.desc()).limit(1)
    )


def assignment_attempt_summaries(db: Session, homework_id: int) -> dict[int, dict]:
    latest = (
        select(
            Attempt.id,
            func.row_number().over(
                partition_by=Attempt.recipient_id, order_by=(Attempt.created_at.desc(), Attempt.id.desc()),
            ).label("position"),
        )
        .join(HomeworkRecipient, HomeworkRecipient.id == Attempt.recipient_id)
        .where(HomeworkRecipient.homework_id == homework_id, Attempt.mode == "full")
        .subquery()
    )
    summaries = db.execute(
        select(Attempt.recipient_id, Attempt.status, Attempt.score, Attempt.results, TestSuite.version)
        .join(latest, Attempt.id == latest.c.id)
        .join(TestSuite, Attempt.suite_id == TestSuite.id)
        .where(latest.c.position == 1)
    )
    return {
        recipient: {
            "status": status, "score": score, "version": version,
            "passed": sum(row["status"] == "accepted" for row in results or []),
            "total": len(results or []),
        }
        for recipient, status, score, results, version in summaries
    }


def can_review_programming(db: Session, recipient: HomeworkRecipient, target: Attempt | None) -> bool:
    if recipient.status != "SUBMITTED" or not target or target.submission_id is None:
        return False
    pending = select(Attempt.id).where(
        Attempt.recipient_id == recipient.id, Attempt.mode == "full",
        Attempt.status.in_(IN_PROGRESS),
    ).exists()
    return not db.scalar(select(pending))


def new_attempt(db: Session, recipient: HomeworkRecipient, data: AttemptInput) -> Attempt:
    # The teacher's update holds FOR UPDATE on the same row.
    homework_id = db.scalar(select(Homework.id).where(Homework.id == recipient.homework_id)
                            .with_for_update(read=True))
    if homework_id is None:
        raise ValueError("Задание недоступно")
    recipient = db.scalars(
        select(HomeworkRecipient).where(HomeworkRecipient.id == recipient.id)
        .with_for_update().execution_options(populate_existing=True)
    ).one_or_none()
    if recipient is None:
        raise ValueError("Задание недоступно")
    suite = latest_suite(db, homework_id)
    if data.version != suite.version:
        raise ValueError(STALE_VERSION_MESSAGE)
    if suite.function_name and len(function_source(data.source, suite.function_name).encode()) > MAX_SOURCE_BYTES:
        raise ValueError("Код вместе с вызовом функции превышает 64 КиБ. Сократите решение.")
    if recipient.status == "COMPLETED":
        raise ValueError("Работа уже принята преподавателем")
    if db.scalar(select(func.count()).select_from(Attempt).where(
        Attempt.recipient_id == recipient.id, Attempt.status.in_(IN_PROGRESS),
    )) >= 2:
        raise ValueError("Дождитесь завершения одной из текущих проверок")
    if data.mode == "examples" and not any(test.public for test in suite.tests):
        raise ValueError("В задании нет открытых тестов")
    timestamp = now()
    attempt = Attempt(
        recipient_id=recipient.id, suite_id=suite.id, runtime=RUNTIME_VERSION,
        source=data.source, mode=data.mode, created_at=timestamp, available_at=timestamp,
    )
    db.add(attempt)
    db.commit()
    return attempt


def list_attempts(db: Session, recipient_id: int, before: str | None, mode=None) -> list[Attempt]:
    query = select(Attempt).where(Attempt.recipient_id == recipient_id)
    if before:
        cursor = db.scalar(query.where(Attempt.id == before))
        if cursor is None:
            return []
        query = query.where(
            (Attempt.created_at < cursor.created_at)
            | ((Attempt.created_at == cursor.created_at) & (Attempt.id < cursor.id))
        )
    if mode:
        query = query.where(Attempt.mode == mode)
    return list(db.scalars(query.options(selectinload(Attempt.suite))
                           .order_by(Attempt.created_at.desc(), Attempt.id.desc()).limit(21)))


def attempt_counts(db: Session, recipient_id: int) -> dict:
    groups = db.execute(select(Attempt.mode, func.count()).where(Attempt.recipient_id == recipient_id)
                        .group_by(Attempt.mode))
    counts = dict.fromkeys(("full", "examples"), 0)
    counts.update(groups.all())
    counts["all"] = sum(counts.values())
    return counts


def read_attempt(db: Session, recipient_id: int, attempt_id: str) -> Attempt | None:
    return db.scalar(
        select(Attempt).options(selectinload(Attempt.suite).selectinload(TestSuite.tests))
        .where(Attempt.recipient_id == recipient_id, Attempt.id == attempt_id)
    )


def attempt_view(attempt: Attempt, *, details=False, teacher=False) -> dict:
    data = {
        "id": attempt.id, "mode": attempt.mode, "status": attempt.status,
        "score": attempt.score, "created_at": attempt.created_at.isoformat(),
        "finished_at": attempt.finished_at.isoformat() if attempt.finished_at else None,
        "runtime": attempt.runtime,
    }
    if teacher:
        data["version"] = attempt.suite.version
    if details:
        tests = {test.number: test for test in attempt.suite.tests}
        rows = []
        for result in attempt.results or []:
            test = tests[result["number"]]
            row = {"number": test.number, "public": test.public, "status": result["status"]}
            if test.public or teacher:
                row.update(stdin=test.stdin, expected=test.expected, stdout=result["stdout"],
                           elapsed_ms=result["elapsed_ms"])
            if teacher:
                row.update(result)
            rows.append(row)
        data.update(version=attempt.suite.version, results=rows, source=attempt.source)
        if teacher:
            examples = [{"stdin": case.stdin, "expected": case.expected}
                        for case in attempt.suite.tests if case.public]
            data["statement"] = {**statement_view(attempt.suite), "description": attempt.suite.description,
                                 "example": examples[0] if examples else None}
    return data
