"""An installation mark shared with the data folder, so a sweep never removes files that belong to another database."""

from alembic import op
import sqlalchemy as sa

revision = "0021_installation"
down_revision = "0020_dashboards"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "installation",
        sa.Column("name", sa.String(64), primary_key=True),
        sa.Column("value", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("installation")
