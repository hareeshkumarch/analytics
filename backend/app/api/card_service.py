import asyncio
import logging
import math
import threading
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from app.application.services.card_executor import CardRun, execute_card, fix_dates, refused, same_rows
from app.application.services.card_spec import as_moment, build_card_spec, part_evidence_id
from app.application.services.verification import answer_headline, figure_match
from app.domain.cards import CardCompare, CardSpec, DatesMode
from app.domain.errors import DomainError, WriteConflictError, public_message
from app.domain.live import is_live
from app.domain.models import RunStatus
from app.domain.query_parts import FilterPredicate
from app.domain.timezone import business_date

if TYPE_CHECKING:
    from app.api.context import ApiContext

logger = logging.getLogger(__name__)

LIVE_CARD_SECONDS = 60


@dataclass(frozen=True, slots=True)
class ShownAnswer:
    run: dict[str, Any] | None
    part: str


def shown_answer(pin: dict[str, Any], pinned: dict[str, Any] | None, latest: dict[str, Any] | None) -> ShownAnswer:
    if latest is None or latest["status"] != RunStatus.COMPLETED.value:
        return ShownAnswer(pinned, pin["part"])
    return ShownAnswer(latest, _part_in(latest, pinned, pin["part"]) if pin["part"] else "")


def _part_in(newer: dict[str, Any], pinned: dict[str, Any] | None, part: str) -> str:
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
        self._live_tries: dict[str, float] = {}

    def cards_for(self, workspace_id: str, shown: Mapping[str, ShownAnswer]) -> dict[str, dict[str, Any]]:
        cards, unbuilt = self.cached(workspace_id, shown)
        for pin_id in unbuilt:
            built = self.build(workspace_id, pin_id, shown[pin_id])
            if built is not None:
                cards[pin_id] = built
        return cards

    def cached(self, workspace_id: str, shown: Mapping[str, ShownAnswer]) -> tuple[dict[str, dict[str, Any]], list[str]]:
        cards: dict[str, dict[str, Any]] = self._state.repo_cards.cards_by_pin(workspace_id, list(shown))
        unbuilt = [
            pin_id
            for pin_id, answer in shown.items()
            if answer.run is not None
            and answer.run["status"] == RunStatus.COMPLETED.value
            and (pin_id not in cards or cards[pin_id]["run_id"] != answer.run["run_id"])
        ]
        return cards, unbuilt

    def build(self, workspace_id: str, pin_id: str, answer: ShownAnswer) -> dict[str, Any] | None:
        try:
            return self._build(workspace_id, pin_id, str((answer.run or {})["run_id"]), answer.part)
        except Exception:  # noqa: BLE001
            logger.exception("Could not build the card of pin %s", pin_id)
            return None

    def out_of_date(self, workspace_id: str, cards: Mapping[str, dict[str, Any]], snapshots: Sequence[dict[str, Any]]) -> list[str]:
        return list(dict.fromkeys([*self._behind_the_calendar(workspace_id, cards), *self._live_and_old(cards, snapshots)]))

    def _live_and_old(self, cards: Mapping[str, dict[str, Any]], snapshots: Sequence[dict[str, Any]]) -> list[str]:
        rerunnable = {pin_id: card for pin_id, card in cards.items() if card["spec"] is not None and card["result"] is not None}
        newest: dict[str, dict[str, Any]] = {}
        for snapshot in snapshots:
            if snapshot.get("approved"):
                newest.setdefault(str(snapshot["source_id"]), snapshot)
        now, moment = datetime.now(timezone.utc), time.monotonic()
        old = []
        for pin_id, card in rerunnable.items():
            read = as_moment(card["result"]["executed_at"])
            tried = self._live_tries.get(card["card_id"], -math.inf)
            if is_live(newest.get(card["source_id"])) and (now - read).total_seconds() > LIVE_CARD_SECONDS and moment - tried > LIVE_CARD_SECONDS:
                self._live_tries[card["card_id"]] = moment
                old.append(pin_id)
        return old

    def _behind_the_calendar(self, workspace_id: str, cards: Mapping[str, dict[str, Any]]) -> list[str]:
        today = business_date(datetime.now(timezone.utc), self._zone(workspace_id))
        return [
            pin_id
            for pin_id, card in cards.items()
            if card["spec"] is not None
            and card["spec"]["dates"]["mode"] == "rolling"
            and card["result"] is not None
            and not card["error"]
            and date.fromisoformat(card["result"]["as_of"]) < today
        ]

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
        semantics = self._ctx.semantics_for(snapshot["snapshot_id"])
        return build_card_spec(run, evidence, snapshot, semantics, self._zone(run["workspace_id"]), part)

    def _baseline(
        self, spec: CardSpec, run: dict[str, Any], evidence: list[dict[str, Any]], snapshot: dict[str, Any], part: str
    ) -> CardRun | None:
        zone = self._zone(run["workspace_id"])
        try:
            baseline = self._execute(spec, snapshot, zone, business_date(as_moment(run["created_at"]), zone))
        except DomainError as exc:
            logger.warning("Could not repeat the queries of run %s: %s", run["run_id"], exc)
            return None
        if is_live(snapshot):
            return baseline
        repeats = _repeats_the_part(evidence, part, baseline) if part else _repeats_the_answer(run, baseline)
        return baseline if repeats else None

    def rerun(self, card: dict[str, Any], trigger: str) -> dict[str, Any]:
        spec = self._saved_queries(card)
        try:
            snapshot = self._newest_data(card)
            previous = (card["result"] or {}).get("definitions")
            run = self._execute(spec, snapshot, self._zone(card["workspace_id"]), previous_definitions=previous)
        except DomainError as exc:
            self._state.repo_cards.record_error(card["card_id"], public_message(exc))
            raise
        stored = self._confirm(card, snapshot["snapshot_id"], run) if is_live(snapshot) and trigger == "open" else None
        stored = stored or self._store(card, snapshot["snapshot_id"], trigger, run)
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

    def _confirm(self, card: dict[str, Any], snapshot_id: str, run: CardRun) -> dict[str, Any] | None:
        confirmed: dict[str, Any] | None = self._state.repo_cards.confirm_result(
            card, snapshot_id=snapshot_id, as_of=run.result["as_of"], result_hash=run.result_hash, duration_ms=run.duration_ms
        )
        return confirmed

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


class CardWarmer:
    def __init__(self, cards: CardService, at_once: int, changed: Callable[[str], None]) -> None:
        self._cards = cards
        self._at_once = at_once
        self._changed = changed
        self._lock = threading.Lock()
        self._working: set[str] = set()

    def working(self) -> frozenset[str]:
        with self._lock:
            return frozenset(self._working)

    def claim(self, pin_ids: Iterable[str]) -> set[str]:
        with self._lock:
            free = {pin_id for pin_id in pin_ids if pin_id not in self._working}
            self._working |= free
            return free

    async def warm(self, workspace_id: str, builds: Mapping[str, ShownAnswer], reruns: Mapping[str, dict[str, Any]]) -> None:
        slots = asyncio.Semaphore(self._at_once)

        async def one(pin_id: str, work: Callable[[], object]) -> None:
            async with slots:
                try:
                    await asyncio.to_thread(work)
                except DomainError as exc:
                    logger.info("Card of pin %s was not brought up to date: %s", pin_id, public_message(exc))
                except Exception:  # noqa: BLE001
                    logger.exception("Card of pin %s was not brought up to date", pin_id)
                finally:
                    with self._lock:
                        self._working.discard(pin_id)
                    self._changed(workspace_id)

        await asyncio.gather(
            *(one(pin_id, partial(self._cards.build, workspace_id, pin_id, answer)) for pin_id, answer in builds.items()),
            *(one(pin_id, partial(self._cards.rerun, card, "open")) for pin_id, card in reruns.items()),
        )


def _changed_meanwhile() -> WriteConflictError:
    return WriteConflictError("This card changed while it was re-running.", remediation="Re-run it again.")


def _repeats_the_part(evidence: list[dict[str, Any]], part: str, baseline: CardRun) -> bool:
    result = baseline.result
    answered = next(item for item in evidence if item["evidence_id"] == part_evidence_id(part))
    shown = {item["evidence_id"] for item in (result["headline"], *result["charts"], *result["tables"]) if item}
    return any(item["evidence_id"] in shown and same_rows(answered, item) for item in result["evidence"])


def _repeats_the_answer(run: dict[str, Any], baseline: CardRun) -> bool:
    stated = answer_headline(run.get("answer") or {})
    shown = baseline.result["headline"]
    if stated is None or shown is None:
        return stated is None and shown is None
    return shown["value"] is not None and figure_match(stated, Decimal(str(shown["value"]))) is not None
