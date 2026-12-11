"""Store the statement alongside the versioned programming tests."""
from alembic import op
import sqlalchemy as sa

revision = "2a9f5ae819cf"
down_revision = "71bddc7796a2"


def upgrade():
    op.add_column("programming_test_suites", sa.Column("description", sa.Text(), nullable=True))
    op.execute("""
        UPDATE programming_test_suites AS suite
        SET description = (SELECT homework.description FROM homeworks AS homework
                           WHERE homework.id = suite.homework_id)
        WHERE NOT EXISTS (SELECT 1 FROM programming_test_suites AS newer
                          WHERE newer.homework_id = suite.homework_id AND newer.version > suite.version)
    """)


def downgrade():
    op.drop_column("programming_test_suites", "description")
