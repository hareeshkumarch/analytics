from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
from typing import Any, TypeVar

K = TypeVar("K")
V = TypeVar("V")


class BoundedRunStore(OrderedDict[K, V]):

    def __init__(self, max_entries: int, keep: Callable[[K, V], bool] | None = None) -> None:
        super().__init__()
        if max_entries < 1:
            raise ValueError("max_entries must be at least 1")
        self.max_entries = max_entries
        self._keep = keep

    def __setitem__(self, key: K, value: V) -> None:
        super().__setitem__(key, value)
        self.move_to_end(key)
        self._evict()

    def setdefault(self, key: K, default: Any = None) -> Any:
        if key in self:
            return self[key]
        self[key] = default
        return default

    def _evict(self) -> None:
        if len(self) <= self.max_entries:
            return
        for key in list(self.keys()):
            if len(self) <= self.max_entries:
                return
            if self._keep is not None and self._keep(key, self[key]):
                continue
            del self[key]
