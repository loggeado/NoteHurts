"""Capa de persistencia SQLite WAL segura para el servidor NoteHurts."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from shared.models import new_id, utc_now_iso
from shared.sync_engine import resolve_note_conflict


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    display_name TEXT NOT NULL DEFAULT '',
    sync_version INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    family_id TEXT NOT NULL,
    refresh_token_hash TEXT NOT NULL UNIQUE,
    device_name TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0,
    replaced_by_hash TEXT,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_sessions_family ON sessions(family_id);

CREATE TABLE IF NOT EXISTS notes (
    user_id TEXT NOT NULL,
    id TEXT NOT NULL,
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
    server_version INTEGER NOT NULL,
    PRIMARY KEY (user_id, id),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_notes_user_version ON notes(user_id, server_version);
CREATE INDEX IF NOT EXISTS idx_notes_user_updated ON notes(user_id, updated_at);
"""


def _row_to_note_dict(row: sqlite3.Row) -> Dict[str, Any]:
    try:
        drawing = json.loads(row["drawing_json"] or "{}")
    except json.JSONDecodeError:
        drawing = {"width": 1200.0, "height": 800.0, "background": "#FCFBF8", "strokes": []}
    try:
        tags = json.loads(row["tags_json"] or "[]")
    except json.JSONDecodeError:
        tags = []
    return {
        "id": row["id"],
        "title": row["title"],
        "content": row["content"],
        "drawing": drawing,
        "is_pinned": bool(row["is_pinned"]),
        "color_tag": row["color_tag"],
        "tags": tags,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "deleted_at": row["deleted_at"],
        "revision": int(row["revision"]),
        "server_version": int(row["server_version"]),
    }


class ServerDatabase:
    """Acceso thread-safe a SQLite en modo WAL."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        Path(db_path).resolve().parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False, timeout=15.0)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA synchronous=NORMAL;")
            self._conn.execute("PRAGMA foreign_keys=ON;")
            self._conn.execute("PRAGMA busy_timeout=10000;")
            self._conn.executescript(SCHEMA_SQL)
            self._conn.commit()
        try:
            os.chmod(db_path, 0o600)
        except OSError:
            pass

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # -------------------- Usuarios --------------------

    def create_user(
        self, username: str, email: str, password_hash: str, display_name: str = ""
    ) -> Dict[str, Any]:
        user_id = new_id()
        now = utc_now_iso()
        shown = (display_name or username).strip()[:64]
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO users (id, username, email, password_hash, display_name, sync_version, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (user_id, username, email, password_hash, shown, now, now),
            )
            self._conn.commit()
        return {
            "id": user_id,
            "username": username,
            "email": email,
            "display_name": shown,
            "sync_version": 0,
            "created_at": now,
        }

    def get_user_by_identifier(self, identifier: str) -> Optional[Dict[str, Any]]:
        ident = (identifier or "").strip()
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM users WHERE username = ? OR email = ? LIMIT 1",
                (ident, ident.lower()),
            ).fetchone()
        return dict(row) if row else None

    def get_user_by_id(self, user_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM users WHERE id = ? LIMIT 1", (user_id,)
            ).fetchone()
        return dict(row) if row else None

    def get_user_stats(self, user_id: str) -> Dict[str, int]:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT
                    COUNT(CASE WHEN deleted_at IS NULL THEN 1 END) AS active_notes,
                    COUNT(CASE WHEN deleted_at IS NULL AND is_pinned = 1 THEN 1 END) AS pinned_notes
                FROM notes WHERE user_id = ?
                """,
                (user_id,),
            ).fetchone()
            u = self._conn.execute(
                "SELECT sync_version FROM users WHERE id = ?", (user_id,)
            ).fetchone()
        return {
            "active_notes": int(row["active_notes"] if row else 0),
            "pinned_notes": int(row["pinned_notes"] if row else 0),
            "sync_version": int(u["sync_version"] if u else 0),
        }

    def update_password(self, user_id: str, new_password_hash: str) -> None:
        now = utc_now_iso()
        with self._lock:
            self._conn.execute(
                "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
                (new_password_hash, now, user_id),
            )
            self._conn.execute("UPDATE sessions SET revoked = 1 WHERE user_id = ?", (user_id,))
            self._conn.commit()

    def delete_user(self, user_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
            self._conn.commit()

    # -------------------- Sesiones (Refresh Tokens) --------------------

    def create_session(
        self,
        user_id: str,
        refresh_token_hash: str,
        ttl_seconds: int,
        device_name: str = "",
        family_id: Optional[str] = None,
    ) -> str:
        session_id = new_id()
        fam = family_id or new_id()
        now = int(time.time())
        expires_at = now + int(ttl_seconds)
        with self._lock:
            # Limpieza ocasional de sesiones expiradas
            self._conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now - 86400,))
            self._conn.execute(
                """
                INSERT INTO sessions (id, user_id, family_id, refresh_token_hash, device_name, created_at, expires_at, revoked)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0)
                """,
                (session_id, user_id, fam, refresh_token_hash, (device_name or "")[:80], now, expires_at),
            )
            self._conn.commit()
        return fam

    def rotate_session(
        self, old_hash: str, new_hash: str, ttl_seconds: int
    ) -> Tuple[Optional[Dict[str, Any]], str]:
        """Rota refresh token con detección de reutilización (replay protection)."""
        now = int(time.time())
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM sessions WHERE refresh_token_hash = ? LIMIT 1", (old_hash,)
            ).fetchone()
            if not row:
                return None, "invalid"
            if row["revoked"]:
                # Si se intenta reusar un token rotado, revocamos toda la familia por seguridad
                if row["replaced_by_hash"]:
                    self._conn.execute(
                        "UPDATE sessions SET revoked = 1 WHERE family_id = ?", (row["family_id"],)
                    )
                    self._conn.commit()
                return None, "revoked"
            if int(row["expires_at"]) <= now:
                self._conn.execute("UPDATE sessions SET revoked = 1 WHERE id = ?", (row["id"],))
                self._conn.commit()
                return None, "expired"

            self._conn.execute(
                "UPDATE sessions SET revoked = 1, replaced_by_hash = ? WHERE id = ?",
                (new_hash, row["id"]),
            )
            new_id_val = new_id()
            self._conn.execute(
                """
                INSERT INTO sessions (id, user_id, family_id, refresh_token_hash, device_name, created_at, expires_at, revoked)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0)
                """,
                (
                    new_id_val,
                    row["user_id"],
                    row["family_id"],
                    new_hash,
                    row["device_name"],
                    now,
                    now + int(ttl_seconds),
                ),
            )
            user_row = self._conn.execute(
                "SELECT id, username, email, display_name, sync_version, created_at FROM users WHERE id = ?",
                (row["user_id"],),
            ).fetchone()
            self._conn.commit()
            if not user_row:
                return None, "invalid"
            return dict(user_row), "ok"

    def revoke_session_by_hash(self, token_hash: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE sessions SET revoked = 1 WHERE refresh_token_hash = ?", (token_hash,)
            )
            self._conn.commit()

    def revoke_all_sessions(self, user_id: str) -> None:
        with self._lock:
            self._conn.execute("UPDATE sessions SET revoked = 1 WHERE user_id = ?", (user_id,))
            self._conn.commit()

    # -------------------- Notas y sincronización --------------------

    def _next_sync_version_locked(self, user_id: str) -> int:
        self._conn.execute(
            "UPDATE users SET sync_version = sync_version + 1 WHERE id = ?", (user_id,)
        )
        row = self._conn.execute(
            "SELECT sync_version FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        return int(row["sync_version"])

    def _upsert_note_locked(self, user_id: str, note: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        row = self._conn.execute(
            "SELECT * FROM notes WHERE user_id = ? AND id = ? LIMIT 1",
            (user_id, note["id"]),
        ).fetchone()

        if row is not None:
            existing = _row_to_note_dict(row)
            winner, _ = resolve_note_conflict(existing, note)
            if winner == "existing":
                return "kept_server", existing

        version = self._next_sync_version_locked(user_id)
        drawing_json = json.dumps(note["drawing"], ensure_ascii=False, separators=(",", ":"))
        tags_json = json.dumps(note["tags"], ensure_ascii=False, separators=(",", ":"))
        self._conn.execute(
            """
            INSERT INTO notes (
                user_id, id, title, content, drawing_json, is_pinned, color_tag,
                tags_json, created_at, updated_at, deleted_at, revision, server_version
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id, id) DO UPDATE SET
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
                server_version = excluded.server_version
            """,
            (
                user_id,
                note["id"],
                note["title"],
                note["content"],
                drawing_json,
                1 if note["is_pinned"] else 0,
                note["color_tag"],
                tags_json,
                note["created_at"],
                note["updated_at"],
                note["deleted_at"],
                note["revision"],
                version,
            ),
        )
        saved = dict(note)
        saved["server_version"] = version
        return "accepted", saved

    def upsert_note(self, user_id: str, note: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        with self._lock:
            status, saved = self._upsert_note_locked(user_id, note)
            self._conn.commit()
            return status, saved

    def soft_delete_note(self, user_id: str, note_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM notes WHERE user_id = ? AND id = ? LIMIT 1",
                (user_id, note_id),
            ).fetchone()
            if not row:
                return None
            existing = _row_to_note_dict(row)
            now = utc_now_iso()
            existing["deleted_at"] = now
            existing["updated_at"] = now
            existing["revision"] = int(existing["revision"]) + 1
            _, saved = self._upsert_note_locked(user_id, existing)
            self._conn.commit()
            return saved

    def list_notes(
        self, user_id: str, since_version: int = 0, include_deleted: bool = False
    ) -> Tuple[List[Dict[str, Any]], int]:
        with self._lock:
            u = self._conn.execute(
                "SELECT sync_version FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            current_version = int(u["sync_version"] if u else 0)
            if include_deleted:
                rows = self._conn.execute(
                    """
                    SELECT * FROM notes
                    WHERE user_id = ? AND server_version > ?
                    ORDER BY server_version ASC
                    """,
                    (user_id, int(since_version)),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT * FROM notes
                    WHERE user_id = ? AND server_version > ? AND deleted_at IS NULL
                    ORDER BY server_version ASC
                    """,
                    (user_id, int(since_version)),
                ).fetchall()
        return [_row_to_note_dict(r) for r in rows], current_version

    def sync_notes(
        self,
        user_id: str,
        last_version: int,
        incoming_notes: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Realiza fusión transaccional bidireccional (push + pull delta)."""
        accepted_ids: List[str] = []
        conflict_notes: List[Dict[str, Any]] = []
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                for note in incoming_notes:
                    status, result_note = self._upsert_note_locked(user_id, note)
                    if status == "accepted":
                        accepted_ids.append(result_note["id"])
                    else:
                        conflict_notes.append(result_note)

                u = self._conn.execute(
                    "SELECT sync_version FROM users WHERE id = ?", (user_id,)
                ).fetchone()
                current_version = int(u["sync_version"] if u else 0)

                rows = self._conn.execute(
                    """
                    SELECT * FROM notes
                    WHERE user_id = ? AND server_version > ?
                    ORDER BY server_version ASC
                    """,
                    (user_id, int(last_version)),
                ).fetchall()
                server_changes = [_row_to_note_dict(r) for r in rows]
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

        # Unir notas conflictivas sin duplicar para garantizar convergencia
        merged_map = {n["id"]: n for n in server_changes}
        for cn in conflict_notes:
            merged_map[cn["id"]] = cn

        return {
            "server_version": current_version,
            "accepted_ids": accepted_ids,
            "conflicts": [n["id"] for n in conflict_notes],
            "server_changes": list(merged_map.values()),
            "server_time": utc_now_iso(),
        }
