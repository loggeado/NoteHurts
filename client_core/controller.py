"""Controlador unificado de NoteHurts para Desktop (GTK4/Tkinter) y Android (Kivy)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from shared.history import HistoryStack
from shared.models import DrawingData, Note, sort_notes, utc_now_iso
from .api_client import ApiError, NoteHurtsApiClient, is_insecure_remote_url, normalize_server_url
from .local_store import LocalStore


@dataclass
class SyncResult:
    ok: bool
    message: str
    uploaded: int = 0
    downloaded: int = 0
    conflicts: int = 0


def _note_snapshot(note: Note) -> Dict[str, str]:
    return {"title": note.title, "content": note.content}


class AppController:
    """Centraliza notas, undo/redo, ordenamiento, fijado, cuenta y sincronización."""

    def __init__(self, db_path: Optional[Path | str] = None) -> None:
        self.store = LocalStore(db_path=db_path)
        self._history_map: Dict[str, HistoryStack[Dict[str, str]]] = {}
        self.current_note_id: Optional[str] = None
        self._seed_welcome_note_if_empty()

    def close(self) -> None:
        self.store.close()

    def _seed_welcome_note_if_empty(self) -> None:
        if self.store.get_setting("welcome_seeded", False):
            return
        if self.store.list_notes(include_deleted=True):
            self.store.set_setting("welcome_seeded", True)
            return
        welcome = Note(
            title="Bienvenido a NoteHurts",
            content=(
                "Tu espacio personal de notas rápidas y bocetos, diseñado para funcionar\n"
                "primero en tu dispositivo y sincronizarse cuando tú decidas.\n\n"
                "• Escribe y edita libremente: todo se guarda localmente.\n"
                "• Usa Deshacer / Rehacer (Ctrl+Z / Ctrl+Y) en cualquier momento.\n"
                "• Fija notas importantes arriba y cambia el orden desde la barra superior.\n"
                "• Abre el botón «Dibujar» dentro de una nota para usar lápiz, bolígrafo,\n"
                "  pincel, marcador, goma y selector de color.\n"
                "• Abre «Cuenta» para crear una cuenta y sincronizar entre Linux, Windows y Android."
            ),
            is_pinned=True,
            color_tag="#C2412D",
        )
        self.store.save_note(welcome, mark_dirty=True)
        self.store.set_setting("welcome_seeded", True)

    # -------------------- Preferencias --------------------

    @property
    def sort_mode(self) -> str:
        return str(self.store.get_setting("sort_mode", "updated_desc"))

    @sort_mode.setter
    def sort_mode(self, value: str) -> None:
        self.store.set_setting("sort_mode", value)

    @property
    def theme_name(self) -> str:
        return str(self.store.get_setting("theme_name", "light"))

    @theme_name.setter
    def theme_name(self, value: str) -> None:
        self.store.set_setting("theme_name", "dark" if value == "dark" else "light")

    @property
    def server_url(self) -> str:
        return str(self.store.get_setting("server_url", "https://tu-servidor.ejemplo"))

    @server_url.setter
    def server_url(self, value: str) -> None:
        self.store.set_setting("server_url", value.strip())

    @property
    def auto_sync(self) -> bool:
        return bool(self.store.get_setting("auto_sync", True))

    @auto_sync.setter
    def auto_sync(self, value: bool) -> None:
        self.store.set_setting("auto_sync", bool(value))

    @property
    def last_sync_at(self) -> Optional[str]:
        return self.store.get_setting("last_sync_at", None)

    @property
    def pending_sync_count(self) -> int:
        return self.store.count_dirty_notes()

    # -------------------- Cuenta y sesión --------------------

    @property
    def account_info(self) -> Optional[Dict[str, Any]]:
        user = self.store.get_setting("account_user", None)
        if not user or not self.store.get_setting("refresh_token", ""):
            return None
        return user

    @property
    def is_logged_in(self) -> bool:
        return self.account_info is not None

    def _build_api_client(self, server_url: Optional[str] = None) -> NoteHurtsApiClient:
        url = normalize_server_url(server_url or self.server_url)

        def on_tokens(payload: Dict[str, Any]) -> None:
            self.store.set_setting("access_token", payload.get("access_token", ""))
            self.store.set_setting("refresh_token", payload.get("refresh_token", ""))
            if payload.get("user"):
                self.store.set_setting("account_user", payload["user"])

        return NoteHurtsApiClient(
            base_url=url,
            access_token=str(self.store.get_setting("access_token", "")),
            refresh_token=str(self.store.get_setting("refresh_token", "")),
            on_tokens_updated=on_tokens,
        )

    def check_insecure_url(self, server_url: str) -> bool:
        try:
            normalized = normalize_server_url(server_url)
        except ApiError:
            return False
        return is_insecure_remote_url(normalized)

    def register_account(
        self, server_url: str, username: str, email: str, password: str, display_name: str = ""
    ) -> Tuple[bool, str]:
        try:
            normalized = normalize_server_url(server_url)
            self.server_url = normalized
            api = self._build_api_client(normalized)
            api.register(username.strip(), email.strip(), password, display_name.strip())
            # Subir todas las notas locales a la nueva cuenta en la primera sincronización
            self.store.set_setting("last_server_version", 0)
            self.store.mark_all_dirty()
            sync_res = self.sync_now()
            if sync_res.ok:
                return True, f"Cuenta creada. {sync_res.message}"
            return True, "Cuenta creada localmente. Podrás sincronizar cuando haya conexión."
        except ApiError as exc:
            return False, exc.message

    def login_account(self, server_url: str, identifier: str, password: str) -> Tuple[bool, str]:
        try:
            normalized = normalize_server_url(server_url)
            self.server_url = normalized
            api = self._build_api_client(normalized)
            prev_user = self.store.get_setting("account_user", None)
            res = api.login(identifier.strip(), password)
            new_user = res.get("user") or {}
            if prev_user and prev_user.get("id") != new_user.get("id"):
                self.store.set_setting("last_server_version", 0)
            self.store.mark_all_dirty()
            sync_res = self.sync_now()
            if sync_res.ok:
                return True, f"Sesión iniciada como {new_user.get('username', '')}. {sync_res.message}"
            return True, f"Sesión iniciada como {new_user.get('username', '')}."
        except ApiError as exc:
            return False, exc.message

    def logout_account(self, all_devices: bool = False) -> None:
        if self.is_logged_in:
            try:
                api = self._build_api_client()
                api.logout(all_devices=all_devices)
            except ApiError:
                pass
        self.store.delete_setting("access_token")
        self.store.delete_setting("refresh_token")
        self.store.delete_setting("account_user")
        self.store.set_setting("last_server_version", 0)

    def change_password(self, current_password: str, new_password: str) -> Tuple[bool, str]:
        if not self.is_logged_in:
            return False, "No has iniciado sesión."
        try:
            api = self._build_api_client()
            api.change_password(current_password, new_password)
            return True, "Contraseña actualizada y demás sesiones cerradas."
        except ApiError as exc:
            return False, exc.message

    def sync_now(self) -> SyncResult:
        if not self.is_logged_in:
            return SyncResult(False, "Inicia sesión en «Cuenta» para sincronizar tus notas.")
        try:
            api = self._build_api_client()
            last_version = int(self.store.get_setting("last_server_version", 0))
            dirty_notes = self.store.list_dirty_notes()
            payload = [n.to_sync_dict() for n in dirty_notes]
            response = api.sync(last_version, payload)
            accepted_ids = response.get("accepted_ids", [])
            server_changes = response.get("server_changes", [])
            conflicts = response.get("conflicts", [])
            new_version = int(response.get("server_version", last_version))
            self.store.apply_sync_result(accepted_ids, server_changes, new_version)
            uploaded = len(accepted_ids)
            downloaded = len(server_changes)
            msg = f"Sincronizado: ↑{uploaded} ↓{downloaded}"
            if conflicts:
                msg += f" ({len(conflicts)} conflicto{'s' if len(conflicts) != 1 else ''} resuelto)"
            return SyncResult(True, msg, uploaded=uploaded, downloaded=downloaded, conflicts=len(conflicts))
        except ApiError as exc:
            return SyncResult(False, exc.message)

    # -------------------- Notas y Undo/Redo --------------------

    def list_notes(self, query: str = "", sort_by: Optional[str] = None) -> List[Note]:
        notes = self.store.list_notes(include_deleted=False)
        q = (query or "").strip().lower()
        if q:
            notes = [
                n for n in notes
                if q in (n.title or "").lower()
                or q in (n.content or "").lower()
                or any(q in t.lower() for t in n.tags)
            ]
        return sort_notes(notes, sort_by or self.sort_mode)

    def get_note(self, note_id: str) -> Optional[Note]:
        return self.store.get_note(note_id)

    def _get_history(self, note: Note) -> HistoryStack[Dict[str, str]]:
        hist = self._history_map.get(note.id)
        if hist is None:
            hist = HistoryStack(initial_state=_note_snapshot(note), max_depth=150)
            self._history_map[note.id] = hist
        return hist

    def open_note(self, note_id: str) -> Optional[Note]:
        note = self.store.get_note(note_id)
        if not note or note.deleted_at:
            return None
        self.current_note_id = note.id
        self._history_map[note.id] = HistoryStack(initial_state=_note_snapshot(note), max_depth=150)
        return note

    def create_note(self, title: str = "", content: str = "", color_tag: str = "") -> Note:
        note = Note(title=title, content=content, color_tag=color_tag)
        self.store.save_note(note, mark_dirty=True)
        self.current_note_id = note.id
        self._history_map[note.id] = HistoryStack(initial_state=_note_snapshot(note), max_depth=150)
        return note

    def update_note_text(
        self, note_id: str, title: str, content: str, record_history: bool = True
    ) -> Optional[Note]:
        note = self.store.get_note(note_id)
        if not note:
            return None
        if note.title == title and note.content == content:
            return note
        note.title = title
        note.content = content
        note.updated_at = utc_now_iso()
        note.revision += 1
        self.store.save_note(note, mark_dirty=True)
        if record_history:
            self._get_history(note).push(_note_snapshot(note))
        return note

    def undo_note(self, note_id: str) -> Optional[Note]:
        note = self.store.get_note(note_id)
        if not note:
            return None
        hist = self._get_history(note)
        prev = hist.undo()
        if prev is None:
            return None
        return self.update_note_text(note_id, prev["title"], prev["content"], record_history=False)

    def redo_note(self, note_id: str) -> Optional[Note]:
        note = self.store.get_note(note_id)
        if not note:
            return None
        hist = self._get_history(note)
        nxt = hist.redo()
        if nxt is None:
            return None
        return self.update_note_text(note_id, nxt["title"], nxt["content"], record_history=False)

    def can_undo(self, note_id: str) -> bool:
        hist = self._history_map.get(note_id)
        return bool(hist and hist.can_undo)

    def can_redo(self, note_id: str) -> bool:
        hist = self._history_map.get(note_id)
        return bool(hist and hist.can_redo)

    def toggle_pin(self, note_id: str) -> Optional[Note]:
        note = self.store.get_note(note_id)
        if not note:
            return None
        note.is_pinned = not note.is_pinned
        note.updated_at = utc_now_iso()
        note.revision += 1
        return self.store.save_note(note, mark_dirty=True)

    def set_color_tag(self, note_id: str, color_hex: str) -> Optional[Note]:
        note = self.store.get_note(note_id)
        if not note:
            return None
        note.color_tag = color_hex or ""
        note.updated_at = utc_now_iso()
        note.revision += 1
        return self.store.save_note(note, mark_dirty=True)

    def save_drawing(self, note_id: str, drawing_data: DrawingData | Dict[str, Any]) -> Optional[Note]:
        note = self.store.get_note(note_id)
        if not note:
            return None
        if isinstance(drawing_data, DrawingData):
            note.drawing = drawing_data.to_dict()
        else:
            note.drawing = DrawingData.from_dict(drawing_data).to_dict()
        note.updated_at = utc_now_iso()
        note.revision += 1
        return self.store.save_note(note, mark_dirty=True)

    def delete_note(self, note_id: str) -> bool:
        deleted = self.store.soft_delete_note(note_id)
        self._history_map.pop(note_id, None)
        if self.current_note_id == note_id:
            self.current_note_id = None
        return deleted is not None

    def export_backup(self, target_path: Path | str) -> int:
        return self.store.export_backup_json(target_path)
