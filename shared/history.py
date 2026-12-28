"""Pila acotada de Deshacer / Rehacer genérica para texto y dibujo."""

from __future__ import annotations

import copy
from typing import Generic, List, Optional, TypeVar

T = TypeVar("T")


class HistoryStack(Generic[T]):
    """Gestiona snapshots inmutables (deep copy) para undo/redo confiable."""

    def __init__(self, initial_state: Optional[T] = None, max_depth: int = 120) -> None:
        self._max_depth = max(10, max_depth)
        self._undo: List[T] = []
        self._redo: List[T] = []
        self._current: Optional[T] = copy.deepcopy(initial_state) if initial_state is not None else None

    def reset(self, state: T) -> None:
        self._undo.clear()
        self._redo.clear()
        self._current = copy.deepcopy(state)

    @property
    def current(self) -> Optional[T]:
        return copy.deepcopy(self._current) if self._current is not None else None

    @property
    def can_undo(self) -> bool:
        return len(self._undo) > 0

    @property
    def can_redo(self) -> bool:
        return len(self._redo) > 0

    @property
    def undo_count(self) -> int:
        return len(self._undo)

    @property
    def redo_count(self) -> int:
        return len(self._redo)

    def push(self, new_state: T) -> bool:
        """Registra un nuevo estado si difiere del actual. Retorna True si hubo cambio."""
        if self._current is not None and new_state == self._current:
            return False
        if self._current is not None:
            self._undo.append(self._current)
            if len(self._undo) > self._max_depth:
                self._undo.pop(0)
        self._current = copy.deepcopy(new_state)
        self._redo.clear()
        return True

    def undo(self) -> Optional[T]:
        if not self._undo:
            return None
        if self._current is not None:
            self._redo.append(self._current)
        self._current = self._undo.pop()
        return copy.deepcopy(self._current)

    def redo(self) -> Optional[T]:
        if not self._redo:
            return None
        if self._current is not None:
            self._undo.append(self._current)
        self._current = self._redo.pop()
        return copy.deepcopy(self._current)
