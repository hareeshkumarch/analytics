from app.domain.roles import Role

READING_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
OWNER_SECTIONS = frozenset({"settings", "routing", "providers", "members"})
VIEWER_ACTIONS = frozenset({
    ("runs", ""), ("metric-runs", ""), ("runs", "cancel"), ("runs", "clarify"),
    ("exports", ""), ("cards", "execute"), ("pins", "refresh"),
})


def needed_role(method: str, rest: str) -> Role:
    parts = [part for part in rest.split("/") if part]
    section = parts[0] if parts else ""
    if method in READING_METHODS:
        return Role.VIEWER
    if section in OWNER_SECTIONS:
        return Role.OWNER
    action = parts[-1] if len(parts) > 1 else ""
    if method == "POST" and (section, action) in VIEWER_ACTIONS:
        return Role.VIEWER
    return Role.EDITOR
