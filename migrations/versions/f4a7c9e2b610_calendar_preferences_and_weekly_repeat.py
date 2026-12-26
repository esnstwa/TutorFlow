"""Add durable calendar display preferences and weekly templates.

Revision ID: f4a7c9e2b610
Revises: d2b3c4d5e6f7
"""
from alembic import op
import sqlalchemy as sa

revision = "f4a7c9e2b610"
down_revision = "d2b3c4d5e6f7"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "weekly_schedule_template_sets",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("teacher_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_week_start", sa.Date(), nullable=False),
        sa.Column("timezone_name", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_weekly_template_sets_teacher_week",
        "weekly_schedule_template_sets",
        ["teacher_id", "source_week_start"],
    )

    op.create_table(
        "weekly_schedule_templates",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("template_set_id", sa.Integer(), sa.ForeignKey("weekly_schedule_template_sets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_lesson_id", sa.Integer(), sa.ForeignKey("lessons.id", ondelete="SET NULL"), nullable=True),
        sa.Column("student_id", sa.Integer(), sa.ForeignKey("students.id", ondelete="CASCADE"), nullable=False),
        sa.Column("weekday", sa.SmallInteger(), nullable=False),
        sa.Column("start_minute", sa.SmallInteger(), nullable=False),
        sa.Column("duration_minutes", sa.SmallInteger(), nullable=False),
        sa.Column("subject", sa.String(length=120), nullable=False),
        sa.Column("topic", sa.String(length=200), nullable=False),
        sa.Column("location", sa.String(length=300), nullable=False),
        sa.Column("meeting_url", sa.String(length=1000), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("weekday BETWEEN 1 AND 7", name="ck_weekly_schedule_templates_weekday"),
        sa.CheckConstraint("start_minute BETWEEN 0 AND 1439", name="ck_weekly_schedule_templates_start_minute"),
        sa.CheckConstraint("duration_minutes BETWEEN 1 AND 1440", name="ck_weekly_schedule_templates_duration"),
        sa.UniqueConstraint("template_set_id", "source_lesson_id", name="uq_weekly_schedule_templates_source"),
    )
    op.create_index(
        "ix_weekly_schedule_templates_weekday",
        "weekly_schedule_templates",
        ["template_set_id", "weekday"],
    )

    op.create_table(
        "weekly_schedule_occurrences",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("template_id", sa.Integer(), sa.ForeignKey("weekly_schedule_templates.id", ondelete="CASCADE"), nullable=False),
        sa.Column("occurrence_date", sa.Date(), nullable=False),
        sa.Column("lesson_id", sa.Integer(), sa.ForeignKey("lessons.id", ondelete="SET NULL"), nullable=True, unique=True),
        sa.Column("state", sa.String(length=40), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "state IN ('created', 'skipped_conflict', 'skipped_student_unavailable', 'deleted')",
            name="ck_weekly_schedule_occurrences_state",
        ),
        sa.UniqueConstraint("template_id", "occurrence_date", name="uq_weekly_schedule_occurrences_template_date"),
    )
    op.create_index(
        "ix_weekly_schedule_occurrences_date",
        "weekly_schedule_occurrences",
        ["occurrence_date"],
    )

    op.create_table(
        "calendar_preferences",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("display_start_minute", sa.SmallInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("display_end_minute", sa.SmallInteger(), server_default=sa.text("1440"), nullable=False),
        sa.Column("auto_repeat_enabled", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "active_template_set_id",
            sa.Integer(),
            sa.ForeignKey("weekly_schedule_template_sets.id", ondelete="SET NULL", name="fk_calendar_preferences_template_set"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "display_start_minute >= 0 AND display_start_minute < display_end_minute AND display_end_minute <= 1440",
            name="ck_calendar_preferences_display_range",
        ),
    )


def downgrade():
    op.drop_table("calendar_preferences")
    op.drop_index("ix_weekly_schedule_occurrences_date", table_name="weekly_schedule_occurrences")
    op.drop_table("weekly_schedule_occurrences")
    op.drop_index("ix_weekly_schedule_templates_weekday", table_name="weekly_schedule_templates")
    op.drop_table("weekly_schedule_templates")
    op.drop_index("ix_weekly_template_sets_teacher_week", table_name="weekly_schedule_template_sets")
    op.drop_table("weekly_schedule_template_sets")
