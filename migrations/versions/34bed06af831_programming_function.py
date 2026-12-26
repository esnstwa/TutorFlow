"""Store the optional Python entry point on each test suite."""

from alembic import op
import sqlalchemy as sa

revision = "34bed06af831"
down_revision = "83fb092dc154"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("programming_test_suites", sa.Column("function_name", sa.String(64), nullable=True))


def downgrade():
    op.drop_column("programming_test_suites", "function_name")
