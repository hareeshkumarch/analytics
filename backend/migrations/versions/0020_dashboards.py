"""Named dashboards. Each pin belongs to one dashboard and can show a single part of its answer."""

from alembic import op
import sqlalchemy as sa

revision = "0020_dashboards"
down_revision = "0019_dashboard_cards"
branch_labels = None
depends_on = None

_PINS_WITHOUT_A_PLACE = """
    SELECT p.pin_id FROM pins p WHERE p.dashboard_id IS NULL OR p.part <> '' OR EXISTS (
        SELECT 1 FROM pins earlier WHERE earlier.workspace_id = p.workspace_id AND earlier.run_id = p.run_id
        AND earlier.dashboard_id IS NOT NULL AND earlier.part = '' AND (earlier.created_at, earlier.pin_id) < (p.created_at, p.pin_id)
    )
"""


def upgrade() -> None:
    op.create_table(
        "dashboards",
        sa.Column("dashboard_id", sa.String(64), primary_key=True),
        sa.Column("workspace_id", sa.String(64), sa.ForeignKey("workspaces.workspace_id"), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("description", sa.Text, nullable=False),
        sa.Column("is_default", sa.Boolean, nullable=False),
        sa.Column("layout_json", sa.JSON, nullable=True),
        sa.Column("layout_version", sa.Integer, nullable=False),
        sa.Column("layout_saved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_dashboards_workspace", "dashboards", ["workspace_id", "created_at"])
    op.create_index("uq_dashboards_default", "dashboards", ["workspace_id"], unique=True, postgresql_where=sa.text("is_default"))
    op.create_table(
        "dashboard_versions",
        sa.Column("dashboard_id", sa.String(64), sa.ForeignKey("dashboards.dashboard_id"), primary_key=True),
        sa.Column("version", sa.Integer, primary_key=True, autoincrement=False),
        sa.Column("layout_json", sa.JSON, nullable=True),
        sa.Column("pin_ids", sa.JSON, nullable=False),
        sa.Column("saved_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.add_column("pins", sa.Column("dashboard_id", sa.String(64), nullable=True))
    op.add_column("pins", sa.Column("part", sa.String(200), server_default="", nullable=False))
    op.execute(
        "INSERT INTO dashboards (dashboard_id, workspace_id, name, description, is_default, layout_version, layout_saved_at, created_at, updated_at) "
        "SELECT 'dash_' || substr(md5(random()::text || workspace_id), 1, 10), workspace_id, 'Dashboard', '', true, 1, now(), now(), now() "
        "FROM (SELECT DISTINCT workspace_id FROM pins) AS pinned"
    )
    op.execute("UPDATE pins SET dashboard_id = d.dashboard_id FROM dashboards d WHERE d.workspace_id = pins.workspace_id")
    op.create_foreign_key("pins_dashboard_id_fkey", "pins", "dashboards", ["dashboard_id"], ["dashboard_id"])
    op.drop_constraint("uq_pins_ws_run", "pins", type_="unique")
    op.create_unique_constraint("uq_pins_dashboard_run_part", "pins", ["dashboard_id", "run_id", "part"])


def downgrade() -> None:
    cards = f"SELECT card_id FROM dashboard_cards WHERE pin_id IN ({_PINS_WITHOUT_A_PLACE})"
    op.execute(f"DELETE FROM card_results WHERE card_id IN ({cards})")
    op.execute(f"DELETE FROM dashboard_cards WHERE pin_id IN ({_PINS_WITHOUT_A_PLACE})")
    op.execute(f"DELETE FROM pins WHERE pin_id IN ({_PINS_WITHOUT_A_PLACE})")
    op.drop_constraint("uq_pins_dashboard_run_part", "pins", type_="unique")
    op.create_unique_constraint("uq_pins_ws_run", "pins", ["workspace_id", "run_id"])
    op.drop_constraint("pins_dashboard_id_fkey", "pins", type_="foreignkey")
    op.drop_column("pins", "part")
    op.drop_column("pins", "dashboard_id")
    op.drop_table("dashboard_versions")
    op.drop_index("uq_dashboards_default", table_name="dashboards")
    op.drop_index("ix_dashboards_workspace", table_name="dashboards")
    op.drop_table("dashboards")
