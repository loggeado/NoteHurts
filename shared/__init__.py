"""Núcleo compartido de NoteHurts (solo librería estándar de Python)."""

from .models import (
    DEFAULT_CANVAS_HEIGHT,
    DEFAULT_CANVAS_WIDTH,
    SORT_OPTIONS,
    TOOL_DEFINITIONS,
    VALID_TOOLS,
    DrawingData,
    Note,
    Stroke,
    is_valid_hex_color,
    new_id,
    sort_notes,
    utc_now_iso,
    validate_drawing_dict,
    validate_note_payload,
)
from .history import HistoryStack
from .sync_engine import resolve_note_conflict

__all__ = [
    "DEFAULT_CANVAS_WIDTH",
    "DEFAULT_CANVAS_HEIGHT",
    "SORT_OPTIONS",
    "TOOL_DEFINITIONS",
    "VALID_TOOLS",
    "DrawingData",
    "Note",
    "Stroke",
    "HistoryStack",
    "is_valid_hex_color",
    "new_id",
    "resolve_note_conflict",
    "sort_notes",
    "utc_now_iso",
    "validate_drawing_dict",
    "validate_note_payload",
]
