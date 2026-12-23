"""Tell open dashboards when a pin, a card, a dashboard or a run's status changes, whichever process made the change."""

from alembic import op

revision = "0022_dashboard_changes"
down_revision = "0021_installation"
branch_labels = None
depends_on = None

_WATCHED = ("pins", "dashboard_cards", "dashboards")


def upgrade() -> None:
    op.execute(
        """
        CREATE FUNCTION stitch_workspace_changed() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                PERFORM pg_notify('stitch_workspace_changes', OLD.workspace_id);
            ELSE
                PERFORM pg_notify('stitch_workspace_changes', NEW.workspace_id);
            END IF;
            RETURN NULL;
        END $$
        """
    )
    for table in _WATCHED:
        op.execute(
            f"CREATE TRIGGER {table}_changed AFTER INSERT OR UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION stitch_workspace_changed()"
        )
    op.execute(
        "CREATE TRIGGER runs_status_changed AFTER UPDATE OF status ON runs "
        "FOR EACH ROW WHEN (OLD.status IS DISTINCT FROM NEW.status) EXECUTE FUNCTION stitch_workspace_changed()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER runs_status_changed ON runs")
    for table in _WATCHED:
        op.execute(f"DROP TRIGGER {table}_changed ON {table}")
    op.execute("DROP FUNCTION stitch_workspace_changed()")
