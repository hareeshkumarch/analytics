"""Dashboard cards keep the exact queries behind a pinned answer, and the result of every re-run."""

from alembic import op
import sqlalchemy as sa

revision = "0019_dashboard_cards"
down_revision = "0018_dataset_notes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "dashboard_cards",
        sa.Column("card_id", sa.String(64), primary_key=True),
        sa.Column("workspace_id", sa.String(64), sa.ForeignKey("workspaces.workspace_id"), nullable=False),
        sa.Column("pin_id", sa.String(64), sa.ForeignKey("pins.pin_id"), nullable=False),
        sa.Column("run_id", sa.String(64), nullable=False),
        sa.Column("source_id", sa.String(128), nullable=False),
        sa.Column("spec_version", sa.Integer, nullable=False),
        sa.Column("spec_json", sa.JSON, nullable=True),
        sa.Column("result_id", sa.String(64), nullable=True),
        sa.Column("error_text", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("pin_id", name="uq_dashboard_cards_pin"),
    )
    op.create_index("ix_dashboard_cards_workspace", "dashboard_cards", ["workspace_id"])
    op.create_table(
        "card_results",
        sa.Column("result_id", sa.String(64), primary_key=True),
        sa.Column("card_id", sa.String(64), sa.ForeignKey("dashboard_cards.card_id"), nullable=False),
        sa.Column("workspace_id", sa.String(64), sa.ForeignKey("workspaces.workspace_id"), nullable=False),
        sa.Column("snapshot_id", sa.String(64), nullable=False),
        sa.Column("spec_version", sa.Integer, nullable=False),
        sa.Column("trigger", sa.String(16), nullable=False),
        sa.Column("result_json", sa.JSON, nullable=False),
        sa.Column("evidence_json", sa.JSON, nullable=True),
        sa.Column("result_hash", sa.String(64), nullable=False),
        sa.Column("duration_ms", sa.Integer, nullable=False),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_card_results_card_executed", "card_results", ["card_id", "executed_at"])


def downgrade() -> None:
    op.drop_index("ix_card_results_card_executed", table_name="card_results")
    op.drop_table("card_results")
    op.drop_index("ix_dashboard_cards_workspace", table_name="dashboard_cards")
    op.drop_table("dashboard_cards")
