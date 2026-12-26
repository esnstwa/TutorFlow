from datetime import datetime
from uuid import uuid4

from sqlalchemy import (
    Boolean, DateTime, ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class TestSuite(Base):
    __tablename__ = "programming_test_suites"
    __table_args__ = (
        UniqueConstraint("homework_id", "version", name="uq_programming_suite_version"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    homework_id: Mapped[int] = mapped_column(ForeignKey("homeworks.id", ondelete="CASCADE"))
    version: Mapped[int]
    language: Mapped[str] = mapped_column(String(16))
    description: Mapped[str | None] = mapped_column(Text)
    function_name: Mapped[str | None] = mapped_column(String(64))
    input_format: Mapped[str] = mapped_column(Text)
    output_format: Mapped[str] = mapped_column(Text)
    constraints: Mapped[str] = mapped_column(Text)
    tests: Mapped[list["TestCase"]] = relationship(
        cascade="all, delete-orphan", order_by="TestCase.number",
    )


class TestCase(Base):
    __tablename__ = "programming_test_cases"
    __table_args__ = (
        UniqueConstraint("suite_id", "number", name="uq_programming_test_number"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    suite_id: Mapped[int] = mapped_column(ForeignKey("programming_test_suites.id", ondelete="CASCADE"))
    number: Mapped[int]
    public: Mapped[bool] = mapped_column(Boolean)
    stdin: Mapped[str] = mapped_column(Text)
    expected: Mapped[str] = mapped_column(Text)


class Attempt(Base):
    __tablename__ = "programming_attempts"
    __table_args__ = (Index("ix_programming_attempt_dispatch", "status", "available_at"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid4().hex)
    recipient_id: Mapped[int] = mapped_column(
        ForeignKey("homework_recipients.id", ondelete="CASCADE"), index=True,
    )
    submission_id: Mapped[int | None] = mapped_column(
        ForeignKey("homework_submissions.id", ondelete="CASCADE"), unique=True,
    )
    suite_id: Mapped[int] = mapped_column(ForeignKey("programming_test_suites.id", ondelete="CASCADE"))
    suite: Mapped[TestSuite] = relationship()
    source: Mapped[str] = mapped_column(Text, deferred=True)
    mode: Mapped[str] = mapped_column(String(8))
    runtime: Mapped[str] = mapped_column(String(48))
    status: Mapped[str] = mapped_column(String(24), default="queued")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_token: Mapped[str | None] = mapped_column(String(32))
    runs: Mapped[int] = mapped_column(Integer, default=0)
    results: Mapped[list | None] = mapped_column(JSON, deferred=True)
    score: Mapped[int | None]
