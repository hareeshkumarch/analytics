from typing import Any

from fastapi import HTTPException

from app.api.run_visibility import require_shareable
from app.api.schemas import AnswerResultOnScreen, AssumptionFlip, OnScreen
from app.application.services.card_spec import part_evidence_id
from app.domain.limits import CARD_TITLE_CHARS

SHOWN_EVIDENCE_KEYS = (
    "evidence_id",
    "operation",
    "purpose",
    "query_ir",
    "columns",
    "rows",
    "row_count",
    "truncated",
    "rows_withheld",
    "currencies",
    "percent_columns",
    "snapshot_id",
)


def _shown(evidence: dict[str, Any]) -> dict[str, Any]:
    return {key: evidence[key] for key in SHOWN_EVIDENCE_KEYS if key in evidence}


def _answer_result(state: Any, workspace_id: str, about: AnswerResultOnScreen) -> dict[str, Any]:
    run = state.repo_runs.get_run(about.run_id)
    if run and run["workspace_id"] == workspace_id:
        require_shareable(run)
    evidence = state.repo_evidence.get(about.run_id, about.evidence_id) if run and run["workspace_id"] == workspace_id else None
    if evidence is None:
        raise HTTPException(status_code=404, detail="The result being asked about was not found")
    charts = (run["answer"] or {}).get("charts") or []
    chart = next((c for c in charts if c.get("evidence_id") == about.evidence_id), None)
    title = str((chart or {}).get("title") or evidence.get("purpose") or "A result of an earlier answer")
    return {
        "kind": about.kind,
        "title": title[:CARD_TITLE_CHARS],
        "source_id": about.run_id,
        "evidence_id": about.evidence_id,
        "evidence": _shown(evidence),
    }


def _dashboard_card(state: Any, workspace_id: str, card_id: str) -> dict[str, Any]:
    card = state.repo_cards.get_card(workspace_id, card_id)
    if card is None:
        raise HTTPException(status_code=404, detail="The card being asked about was not found")
    pin: dict[str, Any] = next((p for p in state.repo_pins.list_pins(workspace_id) if p.get("pin_id") == card["pin_id"]), {})
    result = card.get("result") or {}
    latest = state.repo_cards.get_evidence(workspace_id, card_id, result["result_id"]) if result.get("result_id") else None
    shown_ids = [str(item["evidence_id"]) for item in (result.get("headline"), *(result.get("charts") or ()), *(result.get("tables") or ())) if isinstance(item, dict) and item.get("evidence_id")]
    evidence = next((item for wanted in shown_ids for item in latest or () if item.get("evidence_id") == wanted), None)
    if evidence is None:
        evidence = state.repo_evidence.get(card["run_id"], part_evidence_id(str(card.get("part") or "")))
    if evidence is None:
        raise HTTPException(status_code=409, detail="This card has no result to ask about yet; refresh it first")
    return {
        "kind": "dashboard_card",
        "title": str(pin.get("title") or evidence.get("purpose") or "A dashboard card")[:CARD_TITLE_CHARS],
        "source_id": card_id,
        "evidence_id": evidence["evidence_id"],
        "evidence": _shown(evidence),
    }


def on_screen(state: Any, workspace_id: str, about: OnScreen) -> dict[str, Any]:
    if isinstance(about, AnswerResultOnScreen):
        return _answer_result(state, workspace_id, about)
    return _dashboard_card(state, workspace_id, about.card_id)


def changed_assumption(parent: dict[str, Any], flip: AssumptionFlip) -> dict[str, str]:
    assumptions = (parent.get("answer") or {}).get("assumptions") or []
    found = next((a for a in assumptions if a.get("assumption_id") == flip.assumption_id), None)
    alternatives = list((found or {}).get("alternatives") or ())
    if found is None or flip.choice >= len(alternatives):
        raise HTTPException(status_code=404, detail="That assumption is not part of the earlier answer")
    return {"assumption_id": flip.assumption_id, "assumed": str(found["assumed"]), "instead": str(alternatives[flip.choice])}
