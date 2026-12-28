"""Lógica de cliente multiplataforma (offline-first, stdlib)."""

from .api_client import ApiError, NoteHurtsApiClient
from .controller import AppController, SyncResult
from .local_store import LocalStore, default_data_dir
from .theme import INK_SWATCHES, LIGHT_THEME, DARK_THEME, NOTE_COLOR_TAGS, get_theme

__all__ = [
    "ApiError",
    "AppController",
    "DARK_THEME",
    "INK_SWATCHES",
    "LIGHT_THEME",
    "LocalStore",
    "NOTE_COLOR_TAGS",
    "NoteHurtsApiClient",
    "SyncResult",
    "default_data_dir",
    "get_theme",
]
