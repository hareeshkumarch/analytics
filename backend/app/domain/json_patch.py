import copy
from collections.abc import Sequence
from typing import Any

from app.domain.errors import ValidationError

Operation = dict[str, Any]


class PatchFailed(ValidationError):
    def __init__(self, index: int, message: str) -> None:
        super().__init__(f"Change {index + 1}: {message}", remediation="Read the dashboard again and send changes that fit it.")
        self.index = index


def pointer_tokens(pointer: str) -> list[str]:
    if pointer == "":
        return []
    if not pointer.startswith("/"):
        raise ValueError(f"“{pointer}” is not a JSON pointer: it starts with /")
    return [_unescaped(token) for token in pointer[1:].split("/")]


def pointer_of(tokens: Sequence[str]) -> str:
    return "".join("/" + token.replace("~", "~0").replace("/", "~1") for token in tokens)


def _unescaped(token: str) -> str:
    text, at = [], 0
    while at < len(token):
        if token[at] != "~":
            text.append(token[at])
            at += 1
            continue
        following = token[at + 1 : at + 2]
        if following not in ("0", "1"):
            raise ValueError(f"“~{following}” is not an escape in a JSON pointer: use ~0 for ~ and ~1 for /")
        text.append("~" if following == "0" else "/")
        at += 2
    return "".join(text)


def _index(container: list[Any], token: str, *, appending: bool) -> int:
    if appending and token == "-":
        return len(container)
    if not token.isascii() or not token.isdigit() or (len(token) > 1 and token.startswith("0")):
        raise ValueError(f"“{token}” is not a position in a list")
    index = int(token)
    if index > len(container) or (index == len(container) and not appending):
        raise ValueError(f"position {index} is past the end of a list of {len(container)}")
    return index


def _parent(document: Any, tokens: list[str]) -> Any:
    target = document
    for token in tokens[:-1]:
        target = _child(target, token)
    return target


def _child(target: Any, token: str) -> Any:
    if isinstance(target, dict):
        if token not in target:
            raise ValueError(f"there is no “{token}”")
        return target[token]
    if isinstance(target, list):
        return target[_index(target, token, appending=False)]
    raise ValueError(f"“{token}” is inside a value that has no parts")


def _get(document: Any, tokens: list[str]) -> Any:
    target = document
    for token in tokens:
        target = _child(target, token)
    return target


def _add(document: Any, tokens: list[str], value: Any) -> Any:
    if not tokens:
        return value
    parent, last = _parent(document, tokens), tokens[-1]
    if isinstance(parent, dict):
        parent[last] = value
    elif isinstance(parent, list):
        parent.insert(_index(parent, last, appending=True), value)
    else:
        raise ValueError(f"“{last}” is inside a value that has no parts")
    return document


def _remove(document: Any, tokens: list[str]) -> Any:
    if not tokens:
        raise ValueError("the whole document can't be removed")
    parent, last = _parent(document, tokens), tokens[-1]
    if isinstance(parent, dict):
        if last not in parent:
            raise ValueError(f"there is no “{last}” to remove")
        del parent[last]
    elif isinstance(parent, list):
        del parent[_index(parent, last, appending=False)]
    else:
        raise ValueError(f"“{last}” is inside a value that has no parts")
    return document


def _apply_one(document: Any, operation: Operation) -> Any:
    op, tokens = operation["op"], pointer_tokens(operation["path"])
    if op == "add":
        return _add(document, tokens, copy.deepcopy(operation["value"]))
    if op == "remove":
        return _remove(document, tokens)
    if op == "replace":
        _get(document, tokens)
        return _add(_remove(document, tokens), tokens, copy.deepcopy(operation["value"])) if tokens else copy.deepcopy(operation["value"])
    if op == "test":
        if _get(document, tokens) != operation["value"]:
            raise ValueError(f"{operation['path'] or 'the document'} is not what the change expected")
        return document
    source = pointer_tokens(operation["from"])
    if op == "move" and tokens[: len(source)] == source and tokens != source:
        raise ValueError("a value can't be moved inside itself")
    value = copy.deepcopy(_get(document, source))
    if op == "move":
        document = _remove(document, source)
    return _add(document, tokens, value)


def apply_patch(document: Any, operations: Sequence[Operation]) -> Any:
    patched = copy.deepcopy(document)
    for index, operation in enumerate(operations):
        try:
            patched = _apply_one(patched, operation)
        except ValueError as exc:
            raise PatchFailed(index, str(exc)) from exc
    return patched


def diff(before: Any, after: Any, tokens: tuple[str, ...] = ()) -> list[Operation]:
    if isinstance(before, dict) and isinstance(after, dict):
        changes = [{"op": "remove", "path": pointer_of((*tokens, key))} for key in before if key not in after]
        for key, value in after.items():
            if key not in before:
                changes.append({"op": "add", "path": pointer_of((*tokens, key)), "value": copy.deepcopy(value)})
            else:
                changes.extend(diff(before[key], value, (*tokens, key)))
        return changes
    if isinstance(before, list) and isinstance(after, list) and len(before) == len(after):
        return [change for at, (old, new) in enumerate(zip(before, after)) for change in diff(old, new, (*tokens, str(at)))]
    if before == after and type(before) is type(after):
        return []
    return [{"op": "replace", "path": pointer_of(tokens), "value": copy.deepcopy(after)}]


def guarded(operations: Sequence[Operation], document: Any) -> list[Operation]:
    tests = [
        {"op": "test", "path": operation["path"], "value": copy.deepcopy(_get(document, pointer_tokens(operation["path"])))}
        for operation in operations
        if operation["op"] in ("replace", "remove")
    ]
    return [*tests, *operations]
