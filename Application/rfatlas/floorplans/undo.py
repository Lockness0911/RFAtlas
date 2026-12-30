"""Simple undo/redo stacks for floor plan documents."""

from __future__ import annotations

from rfatlas.floorplans.models import FloorPlanDocument


class UndoStack:
    def __init__(self, *, limit: int = 80) -> None:
        self._limit = limit
        self._undo: list[dict] = []
        self._redo: list[dict] = []

    def clear(self) -> None:
        self._undo.clear()
        self._redo.clear()

    def push(self, doc: FloorPlanDocument) -> None:
        self._undo.append(doc.to_dict())
        if len(self._undo) > self._limit:
            self._undo.pop(0)
        self._redo.clear()

    def can_undo(self) -> bool:
        return len(self._undo) > 1

    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self, current: FloorPlanDocument) -> FloorPlanDocument:
        if not self.can_undo():
            return current
        self._redo.append(current.to_dict())
        self._undo.pop()
        return FloorPlanDocument.from_dict(self._undo[-1])

    def redo(self, current: FloorPlanDocument) -> FloorPlanDocument:
        if not self.can_redo():
            return current
        state = self._redo.pop()
        self._undo.append(state)
        return FloorPlanDocument.from_dict(state)

    def seed(self, doc: FloorPlanDocument) -> None:
        self.clear()
        self._undo.append(doc.to_dict())