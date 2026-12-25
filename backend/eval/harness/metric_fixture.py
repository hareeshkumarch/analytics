from app.adapters.persistence.orm_models import SemanticVersionRow
from app.domain.query_parts import FilterOperator, FilterPredicate
from eval.harness.probe import small_tables
from tests.support import publish_tables

BASE = "/api/v1/workspaces/default"
ENDPOINT = f"{BASE}/metric-runs"
METRIC = {
    "metric_id": "total_amount",
    "display_name": "Total amount",
    "func": "sum",
    "field_id": "amount",
    "expression": "SUM(amount)",
    "grain": "ledger",
    "unit": "INR",
    "currency": "INR",
}
FEBRUARY = {"date_field": "day", "start": "2026-02-01", "end": "2026-02-28"}
NORTH = (FilterPredicate("region", FilterOperator.EQ, "North"),)


def ledger(app):
    snapshot = publish_tables(
        app.state.container, {"ledger": small_tables()["ledger"]}, source_id="src_ledger"
    )
    repo = app.state.repo_snapshots
    source = snapshot["source_id"]
    version = repo.reserve_snapshot_version("default", source, "uploaded_file", "Ledger", {})
    repo.save_snapshot(
        "default",
        source,
        snapshot["snapshot_id"],
        version,
        "schema",
        snapshot,
        "artifact",
        "digest",
        semantics_json={
            "semantic_version_id": "v1",
            "version": 1,
            "approved": True,
            "metrics": [METRIC],
        },
    )
    return {
        "snapshot_id": snapshot["snapshot_id"],
        "metric_id": METRIC["metric_id"],
        "execute_inline": True,
    }


def revoke(app):
    with app.state.session_factory.begin() as db:
        db.get(SemanticVersionRow, "v1").approved = False
