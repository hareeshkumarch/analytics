from typing import Any

_STRINGS: dict[str, Any] = {"type": "array", "items": {"type": "string"}}
_NULLABLE_STRING: dict[str, Any] = {"type": ["string", "null"]}


def _strict(properties: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


PLAN_SCHEMA = _strict(
    {
        "reply": _NULLABLE_STRING,
        "needs_clarification": {"type": "boolean"},
        "clarification_question": _NULLABLE_STRING,
        "goal": {"type": "string"},
        "completion_criteria": _STRINGS,
        "tasks": {
            "type": "array",
            "items": _strict(
                {
                    "task_id": {"type": "string"},
                    "kind": {"type": "string", "enum": ["data_specialist", "reconciliation_specialist", "evidence_reviewer"]},
                    "objective": {"type": "string"},
                    "dependencies": _STRINGS,
                    "required_inputs": _STRINGS,
                    "acceptance_criteria": _STRINGS,
                }
            ),
        },
    }
)

REPLAN_SCHEMA = _strict(
    {
        "action": {"type": "string", "enum": ["remediate", "stop"]},
        "kind": _NULLABLE_STRING,
        "objective": _NULLABLE_STRING,
        "reason": _NULLABLE_STRING,
    }
)

ANSWER_CHECK_SCHEMA = _strict(
    {
        "numbers": {
            "type": "array",
            "items": _strict(
                {
                    "number": {"type": "integer"},
                    "source": {
                        "type": "string",
                        "enum": [
                            "cell", "sum", "average", "difference", "ratio", "percent_change", "row_count",
                            "period", "question", "dataset", "name", "earlier", "nothing",
                        ],
                    },
                    "cells": _STRINGS,
                    "baseline": _STRINGS,
                    "power_of_ten": {"type": "integer"},
                    "percent": {"type": "boolean"},
                    "reads": {"type": "string", "enum": ["value", "rise", "fall", "at_least", "at_most"]},
                }
            ),
        },
        "passages": {
            "type": "array",
            "items": _strict(
                {
                    "passage": {"type": "integer"},
                    "verdict": {"type": "string", "enum": ["right", "wrong", "unsupported"]},
                    "problem": {"type": "string"},
                }
            ),
        },
        "answered": {"type": "string", "enum": ["fully", "partly", "not_answered", "not_in_data"]},
        "missing": {"type": "string"},
        "criteria": {"type": "array", "items": _strict({"criterion": {"type": "integer"}, "met": {"type": "boolean"}})},
        "follow_ups": _STRINGS,
    }
)

REVIEW_SCHEMA = _strict(
    {
        "approved": {"type": "boolean"},
        "gaps": _STRINGS,
        "contradictions": _STRINGS,
        "summary": {"type": "string"},
    }
)
