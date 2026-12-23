from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from app.application.ports.providers import ToolDefinition
from app.domain.dashboards import DashboardDocument
from app.domain.errors import NotFoundError, ValidationError
from app.domain.json_patch import Operation, pointer_tokens

MAX_OPERATIONS = 50
SUMMARY_CHARS = 200
OPERATION_KINDS = ("add", "remove", "replace", "move", "copy", "test")

READ_DASHBOARD_TOOL = ToolDefinition(
    name="read_dashboard",
    description=(
        "Read the person's dashboards. Without dashboard_id it lists them; with one it returns that dashboard as a "
        "document (name, description, layout, and cards keyed by pin id with each card's title and chart look), its "
        "version, and the question behind each card. Read a dashboard before editing it."
    ),
    parameters_schema={
        "type": "object",
        "properties": {"dashboard_id": {"type": "string", "description": "The dashboard to read, from the list; leave out to list them."}},
        "required": [],
    },
    strict=False,
)
EDIT_DASHBOARD_TOOL = ToolDefinition(
    name="edit_dashboard",
    description=(
        "Change a dashboard with RFC 6902 JSON Patch operations on the document read_dashboard returned, when the "
        "person asks for it (\"make that a bar chart\", \"rename the revenue card\", \"take off the refunds card\", "
        "\"move orders to the top\"). Change only what they asked for: every card and place you don't name stays as "
        "it is. Paths use JSON Pointer: /cards/<pin id>/chart is auto, bar, line or area; /cards/<pin id>/title; "
        "/name; /description; /layout/tabs/<n>/sections/<n>/items/<n>. Removing /cards/<pin id> takes the card off. "
        "New cards come from pinning answers, not from this tool. The change is saved at once, and the person can undo it."
    ),
    parameters_schema={
        "type": "object",
        "properties": {
            "dashboard_id": {"type": "string"},
            "version": {"type": "integer", "minimum": 1, "description": "The version read_dashboard returned."},
            "operations": {
                "type": "array",
                "minItems": 1,
                "maxItems": MAX_OPERATIONS,
                "items": {
                    "type": "object",
                    "properties": {
                        "op": {"type": "string", "enum": list(OPERATION_KINDS)},
                        "path": {"type": "string"},
                        "value": {"description": "For add, replace and test."},
                        "from": {"type": "string", "description": "For move and copy."},
                    },
                    "required": ["op", "path"],
                },
            },
            "summary": {
                "type": "string",
                "description": f"What the change does, in a few words in the person's language, shown beside Undo (at most {SUMMARY_CHARS} characters).",
            },
        },
        "required": ["dashboard_id", "version", "operations", "summary"],
    },
    strict=False,
)
DASHBOARD_TOOLS = (READ_DASHBOARD_TOOL, EDIT_DASHBOARD_TOOL)


class DashboardStore(Protocol):
    def list_dashboards(self, workspace_id: str) -> list[dict[str, Any]]: ...

    def document(self, workspace_id: str, dashboard_id: str) -> dict[str, Any] | None: ...

    def edit_document(
        self,
        workspace_id: str,
        dashboard_id: str,
        expected_version: int,
        operations: list[Operation],
        summary: str,
        source: Any,
        checked: Callable[[Any], DashboardDocument],
    ) -> dict[str, Any] | None: ...


class PinStore(Protocol):
    def list_pins(self, workspace_id: str, dashboard_id: str | None = None) -> list[dict[str, Any]]: ...


@dataclass(frozen=True, slots=True)
class DashboardDesk:
    workspace_id: str
    dashboards: DashboardStore
    pins: PinStore
    checked: Callable[[Any], DashboardDocument]
    changed: Callable[[str], None]

    def handle(self, tool: str, arguments: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        return self._edit(arguments) if tool == EDIT_DASHBOARD_TOOL.name else self._read(arguments)

    def _read(self, arguments: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        dashboard_id = arguments.get("dashboard_id")
        if not dashboard_id:
            listed = [
                {key: dashboard[key] for key in ("dashboard_id", "name", "description", "is_default", "card_count")}
                for dashboard in self.dashboards.list_dashboards(self.workspace_id)
            ]
            return {"dashboards": listed}, {"listed": len(listed)}
        state = self._found(self.dashboards.document(self.workspace_id, str(dashboard_id)))
        questions = {pin["pin_id"]: pin["question_text"] for pin in self.pins.list_pins(self.workspace_id, state["dashboard_id"])}
        read = {"dashboard_id": state["dashboard_id"], "version": state["version"], "document": state["document"], "card_questions": questions}
        return read, {"dashboard_id": state["dashboard_id"], "version": state["version"]}

    def _edit(self, arguments: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        version = arguments.get("version")
        if not isinstance(version, int) or isinstance(version, bool) or version < 1:
            raise ValidationError("version is the whole number read_dashboard returned.", failed_fields=("version",))
        summary = " ".join(str(arguments.get("summary") or "").split())
        if not 0 < len(summary) <= SUMMARY_CHARS:
            raise ValidationError(f"summary says what the change does in 1 to {SUMMARY_CHARS} characters.", failed_fields=("summary",))
        operations = _operations(arguments.get("operations"))
        dashboard_id = str(arguments.get("dashboard_id") or "")
        state = self._found(self.dashboards.edit_document(self.workspace_id, dashboard_id, version, operations, summary, "assistant", self.checked))
        self.changed(self.workspace_id)
        edited = {"dashboard_id": state["dashboard_id"], "version": state["version"], "document": state["document"]}
        told = {"dashboard_id": state["dashboard_id"], "dashboard_name": state["document"]["name"], "change": summary, "version": state["version"]}
        return edited, told

    @staticmethod
    def _found(state: dict[str, Any] | None) -> dict[str, Any]:
        if state is None:
            raise NotFoundError("There is no dashboard with that id. Call read_dashboard without dashboard_id to list them.")
        return state


def _operations(raw: Any) -> list[Operation]:
    if not isinstance(raw, list) or not 0 < len(raw) <= MAX_OPERATIONS:
        raise ValidationError(f"operations is a list of 1 to {MAX_OPERATIONS} JSON Patch operations.", failed_fields=("operations",))
    operations: list[Operation] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict) or item.get("op") not in OPERATION_KINDS or not isinstance(item.get("path"), str):
            raise ValidationError(f"Operation {index + 1} needs op (one of {', '.join(OPERATION_KINDS)}) and path.", failed_fields=("operations",))
        operation: Operation = {"op": item["op"], "path": item["path"]}
        if item["op"] in ("add", "replace", "test"):
            if "value" not in item:
                raise ValidationError(f"Operation {index + 1} ({item['op']}) needs value.", failed_fields=("operations",))
            operation["value"] = item["value"]
        if item["op"] in ("move", "copy"):
            if not isinstance(item.get("from"), str):
                raise ValidationError(f"Operation {index + 1} ({item['op']}) needs from.", failed_fields=("operations",))
            operation["from"] = item["from"]
        for pointer in (operation["path"], operation.get("from", "")):
            try:
                pointer_tokens(pointer)
            except ValueError as exc:
                raise ValidationError(f"Operation {index + 1}: {exc}.", failed_fields=("operations",)) from exc
        operations.append(operation)
    return operations
