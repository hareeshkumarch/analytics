from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app.api.context import ApiContext
from app.api.responses import CardOut, CardResultListOut, CardResultOut
from app.api.schemas import ExecuteCardRequest, UpdateCardRequest
from app.domain.cards import CardCompare

HISTORY_LIMIT = 400


def public_card(card: dict[str, Any]) -> dict[str, Any]:
    spec = card["spec"]
    return {
        "card_id": card["card_id"],
        "repeatable": spec is not None,
        "dates": spec["dates"] if spec else None,
        "compare": spec.get("compare") if spec else None,
        "result": card["result"],
        "error": card["error"],
    }


def register(ctx: ApiContext) -> APIRouter:
    router = APIRouter()
    app = ctx.app

    def _card(workspace_id: str, card_id: str) -> dict[str, Any]:
        card: dict[str, Any] | None = app.state.repo_cards.get_card(workspace_id, card_id)
        if card is None:
            raise HTTPException(status_code=404, detail="Card not found")
        return card

    @router.post("/api/v1/workspaces/{workspace_id}/cards/{card_id}/execute", response_model=CardResultOut)
    def execute(workspace_id: str, card_id: str, payload: ExecuteCardRequest | None = None) -> dict[str, Any]:
        card = _card(workspace_id, card_id)
        filters = [item.to_domain() for item in payload.filters] if payload else []
        return ctx.cards.preview(card, filters) if filters else ctx.cards.rerun(card, "manual")

    @router.patch("/api/v1/workspaces/{workspace_id}/cards/{card_id}", response_model=CardOut)
    def update_card(workspace_id: str, card_id: str, payload: UpdateCardRequest) -> dict[str, Any]:
        card = _card(workspace_id, card_id)
        dates = (card["spec"] or {}).get("dates") or {}
        if payload.dates and not dates.get("can_roll"):
            raise HTTPException(status_code=409, detail="This card's dates can't follow the calendar")
        compare: CardCompare | None = None
        if payload.compare:
            compare = {"mode": payload.compare.mode}
            if payload.compare.mode == "baseline" and payload.compare.start and payload.compare.end:
                compare |= {"start": payload.compare.start.isoformat(), "end": payload.compare.end.isoformat()}
        return public_card(ctx.cards.change(card, payload.dates, compare))

    @router.get("/api/v1/workspaces/{workspace_id}/cards/{card_id}/results", response_model=CardResultListOut)
    def list_results(workspace_id: str, card_id: str, limit: int = Query(30, ge=1, le=HISTORY_LIMIT)) -> dict[str, Any]:
        _card(workspace_id, card_id)
        return {"results": app.state.repo_cards.list_results(workspace_id, card_id, limit)}

    @router.get("/api/v1/workspaces/{workspace_id}/cards/{card_id}/results/{result_id}/evidence/{evidence_id}")
    def get_result_evidence(workspace_id: str, card_id: str, result_id: str, evidence_id: str) -> dict[str, Any]:
        stored = app.state.repo_cards.get_evidence(workspace_id, card_id, result_id) or []
        found: dict[str, Any] | None = next((item for item in stored if item.get("evidence_id") == evidence_id), None)
        if found is None:
            raise HTTPException(status_code=404, detail="Evidence not found for this card")
        return found

    return router
