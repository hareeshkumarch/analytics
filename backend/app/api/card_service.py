import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from app.application.services.card_executor import CardRun, execute_card, fix_dates, refused, same_rows
from app.application.services.card_spec import as_moment, build_card_spec, part_evidence_id
from app.application.services.orchestration_service import PRIOR_TURNS
from app.application.services.verification import figure_factor, headline_figure
from app.domain.cards import CardCompare, CardSpec, DatesMode
from app.domain.errors import DomainError, WriteConflictError, public_message
from app.domain.models import RunStatus
from app.domain.query_ir import FilterPredicate
from app.domain.timezone import business_date

if TYPE_CHECKING:
    from app.api.context import ApiContext

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ShownAnswer:
    run: dict[str, Any] | None
    part: str


def shown_answer(pin: dict[str, Any], pinned: dict[str, Any] | None, latest: dict[str, Any] | None) -> ShownAnswer:
    """The newest finished answer is what a card shows; until one finishes, the pinned answer stays."""
    if latest is None or latest["status"] != RunStatus.COMPLETED.value:
        return ShownAnswer(pinned, pin["part"])
    return ShownAnswer(latest, _part_in(latest, pinned, pin["part"]) if pin["part"] else "")


def _part_in(newer: dict[str, Any], pinned: dict[str, Any] | None, part: str) -> str:
    """The chart of a newer answer that takes the pinned one's place. Empty when all of that answer has to be shown."""
    before, now = (((run or {}).get("answer") or {}).get("charts") or [] for run in (pinned, newer))
    wanted = next((chart for chart in before if chart["evidence_id"] == part), None)
    if wanted is None or not now:
        return ""

    def likeness(chart: dict[str, Any]) -> tuple[bool, ...]:
        return tuple(chart.get(key) == wanted.get(key) for key in ("title", "y_fields", "x_field", "chart_type"))

    return str(max(now, key=likeness)["evidence_id"])


class CardService:
    def __init__(self, ctx: "ApiContext") -> None:
        self._ctx = ctx
        self._state = ctx.app.state

    def cards_for(self, workspace_id: str, shown: Mapping[str, ShownAnswer]) -> dict[str, dict[str, Any]]:
        """The card of each pin, rebuilt first where the pin shows a newer answer."""
        cards: dict[str, dict[str, Any]] = self._state.repo_cards.cards_by_pin(workspace_id, list(shown))
        for pin_id, answer in shown.items():
            run, card = answer.run, cards.get(pin_id)
            if run is None or run["status"] != RunStatus.COMPLETED.value or (card and card["run_id"] == run["run_id"]):
                continue
            try:
                cards[pin_id] = self._build(workspace_id, pin_id, run["run_id"], answer.part)
            except Exception:  # noqa: BLE001
                logger.exception("Could not build the card of pin %s", pin_id)
        return cards

    def _build(self, workspace_id: str, pin_id: str, run_id: str, part: str) -> dict[str, Any]:
        run = self._state.repo_runs.get_run(run_id)
        snapshot = self._ctx.snapshot_record(run["snapshot_id"]) or {}
        evidence = self._state.repo_evidence.list_run(run_id)
        spec = self._spec_of(run, evidence, snapshot, part) if snapshot else None
        baseline = self._baseline(spec, run, evidence, snapshot, part) if spec else None
        if spec and baseline is None and not self._redefined_since(run):
            spec = None
        card: dict[str, Any] = self._state.repo_cards.save_card(
            workspace_id=workspace_id, pin_id=pin_id, run_id=run_id, source_id=str(snapshot.get("source_id") or ""), spec=spec
        )
        if baseline is not None and card["result"] is None:
            card["result"] = self._store(card, snapshot["snapshot_id"], "pin", baseline)
        return card

    def _redefined_since(self, run: dict[str, Any]) -> bool:
        return run.get("semantic_version_id") != self._ctx.semantics_for(run["snapshot_id"]).get("semantic_version_id")

    def _spec_of(self, run: dict[str, Any], evidence: list[dict[str, Any]], snapshot: dict[str, Any], part: str) -> CardSpec | None:
        workspace_id, run_id = run["workspace_id"], run["run_id"]
        asked = " ".join(str(run.get(key) or "") for key in ("question", "clarification_answer"))
        turns = self._state.repo_runs.conversation_turns(workspace_id, str(run["conversation_id"]), run_id, PRIOR_TURNS)
        return build_card_spec(
            run,
            evidence,
            snapshot,
            self._ctx.semantics_for(snapshot["snapshot_id"]),
            [asked, *(turn["question"] for turn in reversed(turns))],
            self._zone(workspace_id),
            part,
        )

    def _baseline(
        self, spec: CardSpec, run: dict[str, Any], evidence: list[dict[str, Any]], snapshot: dict[str, Any], part: str
    ) -> CardRun | None:
        """The card's queries on the answer's own data, or None when they don't lead to what the answer showed."""
        zone = self._zone(run["workspace_id"])
        try:
            baseline = self._execute(spec, snapshot, zone, business_date(as_moment(run["created_at"]), zone))
        except DomainError as exc:
            logger.warning("Could not repeat the queries of run %s: %s", run["run_id"], exc)
            return None
        repeats = _repeats_the_part(evidence, part, baseline) if part else _repeats_the_answer(run, baseline)
        return baseline if repeats else None

    def rerun(self, card: dict[str, Any], trigger: str) -> dict[str, Any]:
        """Run the card's saved queries on the newest data and keep the result. No model is involved."""
        spec = self._saved_queries(card)
        try:
            snapshot = self._newest_data(card)
            previous = (card["result"] or {}).get("definitions")
            run = self._execute(spec, snapshot, self._zone(card["workspace_id"]), previous_definitions=previous)
        except DomainError as exc:
            self._state.repo_cards.record_error(card["card_id"], public_message(exc))
            raise
        stored = self._store(card, snapshot["snapshot_id"], trigger, run)
        if stored is None:
            raise _changed_meanwhile()
        return stored

    def change(self, card: dict[str, Any], dates: DatesMode | None, compare: CardCompare | None) -> dict[str, Any]:
        spec = self._saved_queries(card)
        changed: CardSpec = {**spec, "compare": compare} if compare else spec
        if dates == "fixed" and spec["dates"]["mode"] != "fixed":
            changed = fix_dates(changed, self._shown_as_of(card))
        elif dates:
            changed = {**changed, "dates": {**spec["dates"], "mode": dates}}
        if changed == spec:
            return card
        if not self._state.repo_cards.update_spec(card["card_id"], card["spec_version"], changed):
            raise _changed_meanwhile()
        updated: dict[str, Any] = self._state.repo_cards.get_card(card["workspace_id"], card["card_id"])
        return {**updated, "result": self.rerun(updated, "edit"), "error": None}

    def _shown_as_of(self, card: dict[str, Any]) -> date:
        if card["result"]:
            return date.fromisoformat(card["result"]["as_of"])
        return business_date(datetime.now(timezone.utc), self._zone(card["workspace_id"]))

    def preview(self, card: dict[str, Any], filters: Sequence[FilterPredicate]) -> dict[str, Any]:
        spec = self._saved_queries(card)
        snapshot = self._newest_data(card)
        run = self._execute(spec, snapshot, self._zone(card["workspace_id"]), extra_filters=filters)
        return {
            **run.result,
            "card_id": card["card_id"],
            "snapshot_id": snapshot["snapshot_id"],
            "spec_version": card["spec_version"],
            "trigger": "preview",
            "result_hash": run.result_hash,
            "duration_ms": run.duration_ms,
            "executed_at": datetime.now(timezone.utc).isoformat(),
        }

    def _zone(self, workspace_id: str) -> str:
        return str(self._state.repo_workspace_settings.get_business_timezone(workspace_id))

    def _saved_queries(self, card: dict[str, Any]) -> CardSpec:
        spec: CardSpec | None = card["spec"]
        if spec is None:
            raise refused("the queries behind this answer weren't saved")
        return spec

    def _newest_data(self, card: dict[str, Any]) -> dict[str, Any]:
        newest = self._ctx.newest_approved_in_source(card["workspace_id"], card["source_id"])
        snapshot = self._ctx.snapshot_record(newest["snapshot_id"]) if newest else None
        if snapshot is None:
            raise refused("its dataset was deleted, or no version of it is approved")
        return snapshot

    def _execute(self, spec: CardSpec, snapshot: dict[str, Any], zone: str, today: date | None = None, **options: Any) -> CardRun:
        return execute_card(
            spec,
            snapshot,
            self._ctx.semantics_for(snapshot["snapshot_id"]),
            self._ctx.get_query_engine(),
            today=today or business_date(datetime.now(timezone.utc), zone),
            business_timezone=zone,
            **options,
        )

    def _store(self, card: dict[str, Any], snapshot_id: str, trigger: str, run: CardRun) -> dict[str, Any] | None:
        stored: dict[str, Any] | None = self._state.repo_cards.add_result(
            card,
            snapshot_id=snapshot_id,
            trigger=trigger,
            result={key: value for key, value in run.result.items() if key != "evidence"},
            evidence=run.result["evidence"],
            result_hash=run.result_hash,
            duration_ms=run.duration_ms,
        )
        return stored


def _changed_meanwhile() -> WriteConflictError:
    return WriteConflictError("This card changed while it was re-running.", remediation="Re-run it again.")


def _repeats_the_part(evidence: list[dict[str, Any]], part: str, baseline: CardRun) -> bool:
    result = baseline.result
    answered = next(item for item in evidence if item["evidence_id"] == part_evidence_id(part))
    shown = {item["evidence_id"] for item in (result["headline"], *result["charts"], *result["tables"]) if item}
    return any(item["evidence_id"] in shown and same_rows(answered, item) for item in result["evidence"])


def _repeats_the_answer(run: dict[str, Any], baseline: CardRun) -> bool:
    stated = headline_figure(str((run.get("answer") or {}).get("summary_markdown") or ""))
    shown = baseline.result["headline"]
    if stated is None or shown is None:
        return stated is None and shown is None
    return shown["value"] is not None and figure_factor(stated[0], Decimal(str(shown["value"]))) is not None
