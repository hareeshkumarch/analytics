from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.application.services.text_utils import as_data

MAX_SCREEN_ROWS = 50
SCREEN_TASK_ID = "on_screen"
_SCREEN_KINDS = {"answer_result": "result from an earlier answer", "dashboard_card": "dashboard card"}


@dataclass(frozen=True, slots=True)
class RunConversation:
    take_messages: Callable[[bool], list[dict[str, str]]] | None = None
    on_screen: dict[str, Any] | None = None
    changed_assumption: dict[str, str] | None = None


NO_CONVERSATION = RunConversation()


def conversation_for(runs: Any, run_id: str, state: dict[str, Any]) -> RunConversation:
    shown = state.get("on_screen")
    change = state.get("changed_assumption")
    return RunConversation(
        take_messages=lambda close: runs.take_run_messages(run_id, close=close),
        on_screen=shown if isinstance(shown, dict) and isinstance(shown.get("evidence"), dict) else None,
        changed_assumption=change if isinstance(change, dict) else None,
    )


def screen_evidence(shown: dict[str, Any]) -> dict[str, Any]:
    evidence = dict(shown["evidence"])
    evidence["rows_withheld"] = evidence.get("rows_withheld") is not False
    return evidence


def screen_block(shown: dict[str, Any]) -> str:
    evidence = screen_evidence(shown)
    seen: dict[str, Any] = {
        "showing": _SCREEN_KINDS.get(str(shown.get("kind")), "result"),
        "title": shown.get("title"),
        "evidence_id": evidence["evidence_id"],
        "query": evidence.get("query_ir"),
        "columns": evidence.get("columns"),
        "row_count": evidence.get("row_count"),
    }
    if evidence["rows_withheld"]:
        seen["rows_withheld"] = True
    else:
        seen["rows"] = list(evidence.get("rows") or ())[:MAX_SCREEN_ROWS]
    return (
        f"<on_screen>\n{as_data(seen)}\n</on_screen>\n"
        "The person asked while looking at this. Words such as this, it or that drop in the question mean it, and its "
        "query is the starting point: keep its measure, rows and period unless the question changes them. Cite "
        f"[{evidence['evidence_id']}] for figures you take from it."
    )


def changed_block(change: dict[str, str]) -> str:
    flipped = {"assumed_before": change.get("assumed"), "use_instead": change.get("instead")}
    return (
        f"<changed_assumption>\n{as_data(flipped)}\n</changed_assumption>\n"
        "The person flipped one assumption of the previous answer. Answer the same question again with this one reading "
        "changed and the rest kept as before, run the queries it changes again, and say in the first sentence what changed."
    )


def added_block(messages: list[dict[str, str]]) -> str:
    texts = [str(m.get("text") or "") for m in messages]
    return (
        f"<added_while_you_worked>\n{as_data(texts)}\n</added_while_you_worked>\n"
        "The person sent this while you were answering. It refines the question or adds to it: take it into account, run "
        "what it calls for, and write your whole reply again so it covers the question with these additions."
    )
