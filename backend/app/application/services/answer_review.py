import logging
from typing import Any, Callable

from app.adapters.orchestration.deep_agent_runtime import DeepAgentTaskRunner
from app.adapters.orchestration.deep_agents_bridge import estimate_input_tokens
from app.adapters.orchestration.structured_schemas import ANSWER_CHECK_SCHEMA
from app.application import prompts
from app.application.prompts import using_prompt
from app.application.services.answer_check import (
    NOT_CHECKED,
    AnswerCheck,
    CheckedAnswer,
    CheckNotPossible,
    Draft,
)
from app.application.services.answer_stream import AnswerStream
from app.application.services.text_utils import clean_single_line as _clean_objective
from app.domain.events import EventType
from app.domain.limits import CHECK_MAX_OUTPUT_TOKENS
from app.domain.providers import AgentRole, RoutingPolicy

logger = logging.getLogger(__name__)

CHECK_TRIES = 2
CHECKING_ROLES = (AgentRole.EVIDENCE_REVIEWER, AgentRole.PLANNER)


class AnswerReview:
    def __init__(self, routing: Any, runner: DeepAgentTaskRunner) -> None:
        self._routing = routing
        self._runner = runner

    def checked(
        self,
        draft: Draft,
        check: AnswerCheck,
        *,
        emit: Callable[[EventType, dict[str, Any]], None],
        run_id: str,
        policy: RoutingPolicy,
        deadline: float,
        should_cancel: Callable[[], bool],
    ) -> CheckedAnswer:
        emit(EventType.TASK_STATUS, {"task_id": "check", "status": "running"})
        message = asked = check.message(draft)
        checked = NOT_CHECKED
        for attempt in range(1, CHECK_TRIES + 1 if draft.fits else 1):
            try:
                with using_prompt(prompts.ANSWER_CHECK):
                    report, provider, model = self._runner.run_structured(
                        role=self._role(policy, asked),
                        system_prompt=prompts.ANSWER_CHECK.text,
                        user_prompt=asked,
                        schema=ANSWER_CHECK_SCHEMA,
                        run_id=run_id,
                        policy=policy,
                        deadline=deadline,
                        should_cancel=should_cancel,
                        max_output_tokens=CHECK_MAX_OUTPUT_TOKENS,
                    )
                checked = check.read(report, draft, final=attempt == CHECK_TRIES)
                emit(
                    EventType.ROUTE_SELECTED,
                    {"task_id": "check", "provider": provider, "model": model},
                )
                break
            except Exception as exc:  # noqa: BLE001
                if (
                    not isinstance(exc, CheckNotPossible)
                    and getattr(exc, "code", "") != "schema_mismatch"
                ):
                    logger.warning("Run %s: its answer could not be checked", run_id, exc_info=True)
                    break
                logger.info("Run %s: the report on its answer could not be used: %s", run_id, exc)
                asked = f"{message}\n\nYour last report could not be used. {_clean_objective(exc)}. Write the whole report again."
        emit(
            EventType.TASK_STATUS,
            {"task_id": "check", "status": "completed" if checked.complete else "failed"},
        )
        return checked

    @staticmethod
    def checked_and_corrected(
        markdown: str,
        *,
        check: Callable[[str], CheckedAnswer | None],
        correct: Callable[[CheckedAnswer], str] | None,
        may_correct: Callable[[], bool],
        emit: Callable[[EventType, dict[str, Any]], None],
        stream: AnswerStream,
        run_id: str,
    ) -> tuple[str, CheckedAnswer | None]:
        checked = check(markdown)
        if checked is None or correct is None or not checked.open_points() or not may_correct():
            return markdown, checked
        emit(EventType.TASK_STATUS, {"task_id": "correct", "status": "running"})
        stream.rewrite()
        corrected = ""
        try:
            corrected = correct(checked)
        except Exception:  # noqa: BLE001
            logger.warning("Run %s: its answer could not be corrected", run_id, exc_info=True)
        emit(
            EventType.TASK_STATUS,
            {"task_id": "correct", "status": "completed" if corrected else "failed"},
        )
        stream.finish(corrected or markdown)
        return (corrected, check(corrected)) if corrected else (markdown, checked)

    def _role(self, policy: RoutingPolicy, message: str) -> AgentRole:
        needs: dict[str, Any] = {
            "requires_structured": True,
            "requires_tools": False,
            "requires_streaming": False,
        }
        tokens = estimate_input_tokens(({"role": "user", "content": message},))
        select = self._routing.select_candidates
        return next(
            (
                role
                for role in CHECKING_ROLES
                if select(role=role, policy=policy, estimated_input_tokens=tokens, **needs)
            ),
            CHECKING_ROLES[0],
        )
