#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Historial de cambios de la línea de tiempo."""
from __future__ import annotations

from copy import deepcopy
from typing import Any


class TimelineHistory:
    """Mantiene snapshots y navegación undo/redo para clips y recortes."""

    def __init__(self, limit: int = 60) -> None:
        self._limit = max(2, int(limit))
        self._snapshots: list[dict[str, Any]] = []
        self._index = -1

    @property
    def can_undo(self) -> bool:
        return self._index > 0

    @property
    def can_redo(self) -> bool:
        return 0 <= self._index < len(self._snapshots) - 1

    @property
    def undo_index(self) -> int | None:
        return self._index - 1 if self.can_undo else None

    @property
    def redo_index(self) -> int | None:
        return self._index + 1 if self.can_redo else None

    @property
    def index(self) -> int:
        return self._index

    def push(self, snapshot: dict[str, Any], force: bool = False) -> bool:
        """Añade una instantánea y descarta la rama redo cuando hay cambios."""
        candidate = deepcopy(snapshot)
        if self._index >= 0 and not force and candidate == self._snapshots[self._index]:
            return False
        del self._snapshots[self._index + 1:]
        self._snapshots.append(candidate)
        if len(self._snapshots) > self._limit:
            overflow = len(self._snapshots) - self._limit
            del self._snapshots[:overflow]
        self._index = len(self._snapshots) - 1
        return True

    def snapshot_at(self, index: int) -> dict[str, Any] | None:
        if not 0 <= int(index) < len(self._snapshots):
            return None
        return deepcopy(self._snapshots[int(index)])

    def move_to(self, index: int) -> bool:
        if not 0 <= int(index) < len(self._snapshots):
            return False
        self._index = int(index)
        return True

    def clear(self) -> None:
        self._snapshots.clear()
        self._index = -1
