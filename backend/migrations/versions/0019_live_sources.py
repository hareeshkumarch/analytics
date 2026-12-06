"""Live-query sources: one row per source, holding the redacted connection config and the Fernet-encrypted credentials."""

import sqlalchemy as sa
from alembic import op

revision = "0019_live_sources"
down_revision = "0018_dataset_notes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "live_sources",
        sa.Column("source_id", sa.String(64), primary_key=True),
        sa.Column("workspace_id", sa.String(64), sa.ForeignKey("workspaces.workspace_id"), nullable=False),
        sa.Column("family", sa.String(32), nullable=False),
        sa.Column("config_json", sa.JSON, nullable=False),
        sa.Column("encrypted_credentials", sa.Text, nullable=False),
        sa.Column("snapshot_id", sa.String(64), nullable=True),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("live_sources")
