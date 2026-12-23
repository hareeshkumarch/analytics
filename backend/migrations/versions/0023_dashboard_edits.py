"""Every change to a dashboard as a JSON Patch and its inverse, so it can be undone and redone."""

from alembic import op
import sqlalchemy as sa

revision = "0023_dashboard_edits"
down_revision = "0022_dashboard_changes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "dashboard_edits",
        sa.Column("dashboard_id", sa.String(64), sa.ForeignKey("dashboards.dashboard_id"), primary_key=True),
        sa.Column("seq", sa.Integer, primary_key=True, autoincrement=False),
        sa.Column("summary", sa.String(200), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("forward_json", sa.JSON, nullable=False),
        sa.Column("backward_json", sa.JSON, nullable=False),
        sa.Column("undone", sa.Boolean, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("dashboard_edits")
