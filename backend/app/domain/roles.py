from enum import Enum


class Role(str, Enum):
    VIEWER = "viewer"
    EDITOR = "editor"
    OWNER = "owner"


_RANK = {Role.VIEWER: 0, Role.EDITOR: 1, Role.OWNER: 2}

ROLE_DUTIES = {
    Role.VIEWER: "ask questions, open dashboards and export answers",
    Role.EDITOR: "also import data, edit dashboards and definitions, and delete runs",
    Role.OWNER: "also change settings, AI providers and who belongs to the workspace",
}


def allows(held: Role, needed: Role) -> bool:
    return _RANK[held] >= _RANK[needed]
