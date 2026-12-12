"""Add versioned programming homework and durable grading attempts."""

from alembic import op
import sqlalchemy as sa

revision = "71bddc7796a2"
down_revision = "d2b3c4d5e6f7"


def upgrade():
    op.add_column("homeworks", sa.Column("kind", sa.String(16), server_default="regular", nullable=False))
    with op.batch_alter_table("homeworks") as batch:
        batch.create_check_constraint("ck_homeworks_kind", "kind IN ('regular', 'programming')")
    op.create_table(
        "programming_test_suites",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("homework_id", sa.Integer, sa.ForeignKey("homeworks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("language", sa.String(16), nullable=False),
        sa.Column("input_format", sa.Text, nullable=False),
        sa.Column("output_format", sa.Text, nullable=False),
        sa.Column("constraints", sa.Text, nullable=False),
        sa.UniqueConstraint("homework_id", "version", name="uq_programming_suite_version"),
    )
    op.create_table(
        "programming_test_cases",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("suite_id", sa.Integer, sa.ForeignKey("programming_test_suites.id", ondelete="CASCADE"), nullable=False),
        sa.Column("number", sa.Integer, nullable=False),
        sa.Column("public", sa.Boolean, nullable=False),
        sa.Column("stdin", sa.Text, nullable=False),
        sa.Column("expected", sa.Text, nullable=False),
        sa.UniqueConstraint("suite_id", "number", name="uq_programming_test_number"),
    )
    op.create_table(
        "programming_attempts",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("recipient_id", sa.Integer, sa.ForeignKey("homework_recipients.id", ondelete="CASCADE"), nullable=False),
        sa.Column("submission_id", sa.Integer, sa.ForeignKey("homework_submissions.id", ondelete="CASCADE"), unique=True),
        sa.Column("suite_id", sa.Integer, sa.ForeignKey("programming_test_suites.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source", sa.Text, nullable=False),
        sa.Column("mode", sa.String(8), nullable=False),
        sa.Column("runtime", sa.String(48), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("lease_token", sa.String(32)),
        sa.Column("runs", sa.Integer, nullable=False),
        sa.Column("results", sa.JSON),
        sa.Column("score", sa.Integer),
    )
    op.create_index("ix_programming_attempts_recipient_id", "programming_attempts", ["recipient_id"])
    op.create_index("ix_programming_attempt_dispatch", "programming_attempts", ["status", "available_at"])


def downgrade():
    op.drop_table("programming_attempts")
    op.drop_table("programming_test_cases")
    op.drop_table("programming_test_suites")
    with op.batch_alter_table("homeworks") as batch:
        batch.drop_constraint("ck_homeworks_kind", type_="check")
        batch.drop_column("kind")
