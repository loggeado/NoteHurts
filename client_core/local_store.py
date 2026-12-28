"""Almacenamiento local offline-first basado en SQLite para todos los clientes."""

from __future__ import annotations

import json
import os
from pathlib import Path
import platform
import sqlite3
import threading
from typing import Any, Dict, List, Optional

from shared.models import Note, utc_now_iso
from shared.sync_engine import resolve_note_conflict


LOCAL_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS notes (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    drawing_json TEXT NOT NULL DEFAULT '{}',
    is_pinned INTEGER NOT NULL DEFAULT 0,
    color_tag TEXT NOT NULL DEFAULT '',
    tags_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT,
    revision INTEGER NOT NULL DEFAULT 1,
    server_version INTEGER NOT NULL DEFAULT 0,
    is_dirty INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX IF NOT EXISTS idx_local_notes_updated ON notes(updated_at);
CREATE INDEX IF NOT EXISTS idx_local_notes_dirty ON notes(is_dirty);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def default_data_dir(app_name: str = "NoteHurts") -> Path:
    """Devuelve el directorio estándar de datos por plataforma."""
    system = platform.system().lower()
    if "windows" in system:
        base = os.getenv("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / app_name
    if "darwin" in system:
        return Path.home() / "Library" / "Application Support" / app_name
    xdg = os.getenv("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(xdg) / app_name.lower()


def _row_to_note(row: sqlite3.Row) -> Note:
    return Note.from_dict(
        {
            "id": row["id"],
            "title": row["title"],
            "content": row["content"],
            "drawing": row["drawing_json"],
            "is_pinned": bool(row["is_pinned"]),
            "color_tag": row["color_tag"],
            "tags": row["tags_json"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "deleted_at": row["deleted_at"],
            "revision": row["revision"],
            "server_version": row["server_version"],
        },
        is_dirty=bool(row["is_dirty"]),
    )


class LocalStore:
    """BD SQLite local segura que funciona al 100% sin conexión a internet."""

    def __init__(self, db_path: Optional[Path | str] = None) -> None:
        if db_path is None:
            data_dir = default_data_dir()
            data_dir.mkdir(parents=True, exist_ok=True)
            self.db_path = data_dir / "notehurts_local.db"
        else:
            self.db_path = Path(db_path)
            self.db_path.parent.mkdir(parents=True, exist_ok=True)

        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False, timeout=15.0)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA synchronous=NORMAL;")
            self._conn.execute("PRAGMA busy_timeout=10000;")
            self._conn.executescript(LOCAL_SCHEMA_SQL)
            self._conn.commit()
        try:
            os.chmod(self.db_path, 0o600)
        except OSError:
            pass

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # -------------------- Ajustes y sesión --------------------

    def get_setting(self, key: str, default: Any = None) -> Any:
        with self._lock:
            row = self._conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        if not row:
            return default
        try:
            return json.loads(row["value"])
        except json.JSONDecodeError:
            return row["value"]

    def set_setting(self, key: str, value: Any) -> None:
        serialized = json.dumps(value, ensure_ascii=False)
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO settings (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, serialized),
            )
            self._conn.commit()

    def delete_setting(self, key: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM settings WHERE key = ?", (key,))
            self._conn.commit()

    # -------------------- CRUD de notas --------------------

    def save_note(self, note: Note, mark_dirty: bool = True) -> Note:
        note.is_dirty = mark_dirty
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO notes (
                    id, title, content, drawing_json, is_pinned, color_tag,
                    tags_json, created_at, updated_at, deleted_at, revision,
                    server_version, is_dirty
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    title = excluded.title,
                    content = excluded.content,
                    drawing_json = excluded.drawing_json,
                    is_pinned = excluded.is_pinned,
                    color_tag = excluded.color_tag,
                    tags_json = excluded.tags_json,
                    created_at = excluded.created_at,
                    updated_at = excluded.updated_at,
                    deleted_at = excluded.deleted_at,
                    revision = excluded.revision,
                    server_version = excluded.server_version,
                    is_dirty = excluded.is_dirty
                """,
                (
                    note.id,
                    note.title,
                    note.content,
                    note.drawing_json(),
                    1 if note.is_pinned else 0,
                    note.color_tag or "",
                    json.dumps(note.tags, ensure_ascii=False),
                    note.created_at,
                    note.updated_at,
                    note.deleted_at,
                    int(note.revision),
                    int(note.server_version),
                    1 if mark_dirty else 0,
                ),
            )
            self._conn.commit()
        return note

    def get_note(self, note_id: str) -> Optional[Note]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM notes WHERE id = ? LIMIT 1", (note_id,)).fetchone()
        return _row_to_note(row) if row else None

    def list_notes(self, include_deleted: bool = False) -> List[Note]:
        with self._lock:
            if include_deleted:
                rows = self._conn.execute("SELECT * FROM notes").fetchall()
            else:
                rows = self._conn.execute("SELECT * FROM notes WHERE deleted_at IS NULL").fetchall()
        return [_row_to_note(r) for r in rows]

    def list_dirty_notes(self) -> List[Note]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM notes WHERE is_dirty = 1").fetchall()
        return [_row_to_note(r) for r in rows]

    def count_dirty_notes(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) AS c FROM notes WHERE is_dirty = 1").fetchone()
        return int(row["c"] if row else 0)

    def soft_delete_note(self, note_id: str) -> Optional[Note]:
        note = self.get_note(note_id)
        if not note:
            return None
        now = utc_now_iso()
        note.deleted_at = now
        note.updated_at = now
        note.revision += 1
        return self.save_note(note, mark_dirty=True)

    def mark_all_dirty(self) -> None:
        """Útil al iniciar sesión por primera vez para subir todas las notas locales."""
        with self._lock:
            self._conn.execute("UPDATE notes SET is_dirty = 1")
            self._conn.commit()

    def apply_sync_result(
        self,
        accepted_ids: List[str],
        server_changes: List[Dict[str, Any]],
        new_server_version: int,
    ) -> None:
        """Aplica cambios confirmados por el servidor de forma atómica."""
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                if accepted_ids:
                    placeholders = ",".join("?" for _ in accepted_ids)
                    self._conn.execute(
                        f"UPDATE notes SET is_dirty = 0 WHERE id IN ({placeholders})",
                        accepted_ids,
                    )
                for remote_raw in server_changes:
                    remote_note = Note.from_dict(remote_raw, is_dirty=False)
                    local_row = self._conn.execute(
                        "SELECT * FROM notes WHERE id = ? LIMIT 1", (remote_note.id,)
                    ).fetchone()
                    if local_row is not None and bool(local_row["is_dirty"]):
                        local_note = _row_to_note(local_row)
                        winner, _ = resolve_note_conflict(local_note.to_sync_dict(), remote_raw)
                        if winner == "existing":
                            # El cambio local ocurrió durante la petición de sync: lo conservamos dirty.
                            continue
                    self._conn.execute(
                        """
                        INSERT INTO notes (
                            id, title, content, drawing_json, is_pinned, color_tag,
                            tags_json, created_at, updated_at, deleted_at, revision,
                            server_version, is_dirty
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                        ON CONFLICT(id) DO UPDATE SET
                            title = excluded.title,
                            content = excluded.content,
                            drawing_json = excluded.drawing_json,
                            is_pinned = excluded.is_pinned,
                            color_tag = excluded.color_tag,
                            tags_json = excluded.tags_json,
                            created_at = excluded.created_at,
                            updated_at = excluded.updated_at,
                            deleted_at = excluded.deleted_at,
                            revision = excluded.revision,
                            server_version = excluded.server_version,
                            is_dirty = 0
                        """,
                        (
                            remote_note.id,
                            remote_note.title,
                            remote_note.content,
                            remote_note.drawing_json(),
                            1 if remote_note.is_pinned else 0,
                            remote_note.color_tag or "",
                            json.dumps(remote_note.tags, ensure_ascii=False),
                            remote_note.created_at,
                            remote_note.updated_at,
                            remote_note.deleted_at,
                            int(remote_note.revision),
                            int(remote_note.server_version),
                        ),
                    )
                self._conn.execute(
                    """
                    INSERT INTO settings (key, value) VALUES ('last_server_version', ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value
                    """,
                    (json.dumps(int(new_server_version)),),
                )
                self._conn.execute(
                    """
                    INSERT INTO settings (key, value) VALUES ('last_sync_at', ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value
                    """,
                    (json.dumps(utc_now_iso()),),
                )
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    def export_backup_json(self, target_path: Path | str) -> int:
        notes = [n.to_sync_dict() for n in self.list_notes(include_deleted=False)]
        payload = {
            "app": "NoteHurts",
            "version": 1,
            "exported_at": utc_now_iso(),
            "notes": notes,
        }
        Path(target_path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return len(notes)

    def clear_notes(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM notes")
            self._conn.execute("DELETE FROM settings WHERE key IN ('last_server_version', 'last_sync_at')")
            self._conn.commit()
