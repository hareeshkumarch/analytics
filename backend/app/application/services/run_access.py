from collections.abc import Callable, Mapping
from dataclasses import dataclass

from app.domain.errors import SecurityPolicyError
from app.domain.roles import Role


@dataclass(frozen=True, slots=True)
class RunActor:
    user_id: str
    role: Role

    def context(self) -> dict[str, object]:
        context: dict[str, object] = {"actor_id": self.user_id}
        if self.role == Role.VIEWER:
            context["read_only"] = True
        return context


def run_is_read_only(
    state: Mapping[str, object],
    workspace_id: str,
    current_role: Callable[[str, str], Role | None],
) -> bool:
    read_only = bool(state.get("read_only"))
    if "actor_id" not in state:
        return read_only
    actor_id = state["actor_id"]
    role = current_role(actor_id, workspace_id) if isinstance(actor_id, str) and actor_id else None
    if role is None:
        raise SecurityPolicyError("The person who started this run no longer has workspace access.")
    return read_only or role == Role.VIEWER
