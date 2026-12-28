"""Aplicación móvil Android de NoteHurts (Kivy, offline-first + sincronización)."""

from __future__ import annotations

from pathlib import Path
import sys
import threading

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(ROOT_DIR.parent) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR.parent))

from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.screenmanager import Screen, ScreenManager
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput

from client_core.controller import AppController
from client_core.theme import get_theme, hex_to_rgba_float
from drawing_canvas import MobileDrawingView
from shared.models import DrawingData, SORT_OPTIONS


class NotesListScreen(Screen):
    def __init__(self, app_ref: "NoteHurtsAndroidApp", **kwargs) -> None:
        super().__init__(name="list", **kwargs)
        self.app_ref = app_ref
        self._build_ui()

    def _build_ui(self) -> None:
        t = self.app_ref.theme
        Window.clearcolor = hex_to_rgba_float(t["bg_sidebar"], 1.0)
        root = BoxLayout(orientation="vertical", padding=10, spacing=8)

        # Cabecera
        header = BoxLayout(size_hint_y=None, height=50, spacing=8)
        header.add_widget(
            Label(
                text="[b]NoteHurts[/b][color=#C2412D].[/color]",
                markup=True,
                font_size="22sp",
                color=hex_to_rgba_float(t["text_primary"], 1.0),
                halign="left",
                valign="middle",
            )
        )
        btn_account = self.app_ref.make_btn("Cuenta", lambda *_: self.app_ref.open_account())
        btn_account.size_hint_x = None
        btn_account.width = 96
        btn_new = self.app_ref.make_btn("+ Nueva", lambda *_: self.app_ref.create_and_open_note(), accent=True)
        btn_new.size_hint_x = None
        btn_new.width = 104
        header.add_widget(btn_account)
        header.add_widget(btn_new)
        root.add_widget(header)

        # Búsqueda y orden
        self.search_input = TextInput(
            hint_text="Buscar notas...",
            multiline=False,
            size_hint_y=None,
            height=42,
            background_color=hex_to_rgba_float(t["bg_surface"], 1.0),
            foreground_color=hex_to_rgba_float(t["text_primary"], 1.0),
        )
        self.search_input.bind(text=lambda *_: self.refresh())
        root.add_widget(self.search_input)

        self._sort_map = {lbl: key for key, lbl in SORT_OPTIONS}
        rev = {key: lbl for key, lbl in SORT_OPTIONS}
        self.sort_spinner = Spinner(
            text=rev.get(self.app_ref.controller.sort_mode, SORT_OPTIONS[0][1]),
            values=[lbl for _, lbl in SORT_OPTIONS],
            size_hint_y=None,
            height=40,
            background_normal="",
            background_color=hex_to_rgba_float(t["bg_surface"], 1.0),
            color=hex_to_rgba_float(t["text_primary"], 1.0),
        )
        self.sort_spinner.bind(text=self._on_sort)
        root.add_widget(self.sort_spinner)

        # Lista scrollable
        scroll = ScrollView()
        self.list_container = GridLayout(cols=1, spacing=8, size_hint_y=None, padding=(0, 4))
        self.list_container.bind(minimum_height=self.list_container.setter("height"))
        scroll.add_widget(self.list_container)
        root.add_widget(scroll)

        self.status_lbl = Label(
            text="Modo local",
            size_hint_y=None,
            height=26,
            font_size="12sp",
            color=hex_to_rgba_float(t["text_secondary"], 1.0),
        )
        root.add_widget(self.status_lbl)
        self.add_widget(root)

    def _on_sort(self, _spinner, text: str) -> None:
        self.app_ref.controller.sort_mode = self._sort_map.get(text, "updated_desc")
        self.refresh()

    def refresh(self) -> None:
        t = self.app_ref.theme
        self.list_container.clear_widgets()
        notes = self.app_ref.controller.list_notes(query=self.search_input.text)
        pinned = [n for n in notes if n.is_pinned]
        regular = [n for n in notes if not n.is_pinned]

        def add_group(title: str, items):
            if not items:
                return
            lbl = Label(
                text=f"[b]{title}[/b]",
                markup=True,
                size_hint_y=None,
                height=26,
                font_size="11sp",
                color=hex_to_rgba_float(t["text_muted"], 1.0),
                halign="left",
            )
            lbl.bind(size=lbl.setter("text_size"))
            self.list_container.add_widget(lbl)
            for n in items:
                badges = []
                if n.is_pinned:
                    badges.append("Fijada")
                if n.has_drawing:
                    badges.append("Dibujo")
                meta = f"  ·  {' · '.join(badges)}" if badges else ""
                btn = Button(
                    text=f"[b]{n.display_title[:36]}[/b]{meta}\n[size=12sp]{n.preview_text[:58]}[/size]",
                    markup=True,
                    halign="left",
                    valign="middle",
                    size_hint_y=None,
                    height=74,
                    padding=(14, 8),
                    background_normal="",
                    background_color=hex_to_rgba_float(t["bg_surface"], 1.0),
                    color=hex_to_rgba_float(t["text_primary"], 1.0),
                )
                btn.bind(size=lambda w, s: setattr(w, "text_size", (s[0] - 28, None)))
                btn.bind(on_release=lambda _b, nid=n.id: self.app_ref.open_note(nid))
                self.list_container.add_widget(btn)

        add_group("FIJADAS", pinned)
        add_group("NOTAS" if pinned else "TODAS LAS NOTAS", regular)

        pending = self.app_ref.controller.pending_sync_count
        if self.app_ref.controller.is_logged_in:
            user = (self.app_ref.controller.account_info or {}).get("username", "")
            self.status_lbl.text = f"Cuenta: {user} · {pending} pendiente{'s' if pending != 1 else ''}"
        else:
            self.status_lbl.text = f"Modo local sin conexión · {len(notes)} nota{'s' if len(notes) != 1 else ''}"


class NoteEditorScreen(Screen):
    def __init__(self, app_ref: "NoteHurtsAndroidApp", **kwargs) -> None:
        super().__init__(name="editor", **kwargs)
        self.app_ref = app_ref
        self.note_id: str | None = None
        self._suppress = False
        self._build_ui()

    def _build_ui(self) -> None:
        t = self.app_ref.theme
        root = BoxLayout(orientation="vertical", padding=10, spacing=8)

        bar = BoxLayout(size_hint_y=None, height=46, spacing=5)
        bar.add_widget(self.app_ref.make_btn("← Notas", self._go_back))
        bar.add_widget(self.app_ref.make_btn("Desh.", self._undo))
        bar.add_widget(self.app_ref.make_btn("Reh.", self._redo))
        self.btn_pin = self.app_ref.make_btn("Fijar", self._toggle_pin)
        bar.add_widget(self.btn_pin)
        bar.add_widget(self.app_ref.make_btn("Dibujar", self._open_draw, accent=True))
        bar.add_widget(self.app_ref.make_btn("Borrar", self._delete))
        root.add_widget(bar)

        self.title_input = TextInput(
            hint_text="Título de la nota...",
            multiline=False,
            size_hint_y=None,
            height=50,
            font_size="20sp",
            background_color=hex_to_rgba_float(t["bg_canvas"], 1.0),
            foreground_color=hex_to_rgba_float(t["text_primary"], 1.0),
        )
        self.title_input.bind(text=lambda *_: self._save(False))
        root.add_widget(self.title_input)

        self.body_input = TextInput(
            hint_text="Escribe aquí tus ideas...",
            multiline=True,
            font_size="15sp",
            background_color=hex_to_rgba_float(t["bg_canvas"], 1.0),
            foreground_color=hex_to_rgba_float(t["text_primary"], 1.0),
        )
        self.body_input.bind(text=lambda *_: self._save(False))
        root.add_widget(self.body_input)

        save_row = BoxLayout(size_hint_y=None, height=40, spacing=8)
        self.feedback = Label(text="Guardado localmente", font_size="12sp", color=hex_to_rgba_float(t["text_secondary"], 1.0))
        btn_save = self.app_ref.make_btn("Guardar", lambda *_: self._save(True), accent=True)
        btn_save.size_hint_x = None
        btn_save.width = 110
        save_row.add_widget(self.feedback)
        save_row.add_widget(btn_save)
        root.add_widget(save_row)

        self.add_widget(root)

    def load_note(self, note_id: str) -> None:
        note = self.app_ref.controller.open_note(note_id)
        if not note:
            return
        self._suppress = True
        self.note_id = note.id
        self.title_input.text = note.title
        self.body_input.text = note.content
        self.btn_pin.text = "Desfijar" if note.is_pinned else "Fijar"
        self.feedback.text = "Guardado localmente"
        self._suppress = False

    def _save(self, explicit: bool) -> None:
        if self._suppress or not self.note_id:
            return
        self.app_ref.controller.update_note_text(self.note_id, self.title_input.text, self.body_input.text)
        self.feedback.text = "Guardado ✓" if explicit else "Guardado localmente"

    def _undo(self, _btn) -> None:
        if not self.note_id:
            return
        restored = self.app_ref.controller.undo_note(self.note_id)
        if restored:
            self._suppress = True
            self.title_input.text = restored.title
            self.body_input.text = restored.content
            self._suppress = False
            self.feedback.text = "Cambio deshecho"

    def _redo(self, _btn) -> None:
        if not self.note_id:
            return
        restored = self.app_ref.controller.redo_note(self.note_id)
        if restored:
            self._suppress = True
            self.title_input.text = restored.title
            self.body_input.text = restored.content
            self._suppress = False
            self.feedback.text = "Cambio rehecho"

    def _toggle_pin(self, _btn) -> None:
        if not self.note_id:
            return
        updated = self.app_ref.controller.toggle_pin(self.note_id)
        if updated:
            self.btn_pin.text = "Desfijar" if updated.is_pinned else "Fijar"

    def _open_draw(self, _btn) -> None:
        if not self.note_id:
            return
        self._save(False)
        self.app_ref.open_drawing(self.note_id)

    def _delete(self, _btn) -> None:
        if not self.note_id:
            return
        self.app_ref.controller.delete_note(self.note_id)
        self.note_id = None
        self.app_ref.go_list()

    def _go_back(self, _btn) -> None:
        self._save(False)
        self.app_ref.go_list()


class NoteHurtsAndroidApp(App):
    title = "NoteHurts"

    def build(self):
        data_db = Path(self.user_data_dir) / "notehurts_local.db"
        self.controller = AppController(db_path=data_db)
        self.theme = get_theme(self.controller.theme_name)
        self.sm = ScreenManager()

        self.list_screen = NotesListScreen(self)
        self.editor_screen = NoteEditorScreen(self)
        self.draw_screen = Screen(name="draw")
        self.draw_view = MobileDrawingView(
            self.controller.theme_name,
            on_save=self._on_drawing_saved,
            on_close=lambda: setattr(self.sm, "current", "editor"),
        )
        self.draw_screen.add_widget(self.draw_view)
        self._drawing_note_id: str | None = None

        self.sm.add_widget(self.list_screen)
        self.sm.add_widget(self.editor_screen)
        self.sm.add_widget(self.draw_screen)
        self.list_screen.refresh()
        return self.sm

    def make_btn(self, text: str, callback, accent: bool = False) -> Button:
        t = self.theme
        b = Button(
            text=text,
            background_normal="",
            background_color=hex_to_rgba_float(t["accent"] if accent else t["bg_surface"], 1.0),
            color=hex_to_rgba_float(t["accent_text"] if accent else t["text_primary"], 1.0),
            font_size="13sp",
            bold=accent,
        )
        b.bind(on_release=callback)
        return b

    def create_and_open_note(self) -> None:
        note = self.controller.create_note()
        self.open_note(note.id)

    def open_note(self, note_id: str) -> None:
        self.editor_screen.load_note(note_id)
        self.sm.current = "editor"

    def open_drawing(self, note_id: str) -> None:
        note = self.controller.get_note(note_id)
        if not note:
            return
        self._drawing_note_id = note_id
        self.draw_view.load_drawing(note.drawing)
        self.sm.current = "draw"

    def _on_drawing_saved(self, drawing: DrawingData) -> None:
        if self._drawing_note_id:
            self.controller.save_drawing(self._drawing_note_id, drawing)

    def go_list(self) -> None:
        self.list_screen.refresh()
        self.sm.current = "list"

    def open_account(self) -> None:
        t = self.theme
        box = BoxLayout(orientation="vertical", spacing=8, padding=12)
        status = Label(text="", size_hint_y=None, height=40, color=hex_to_rgba_float(t["text_secondary"], 1.0))

        if self.controller.is_logged_in:
            user = self.controller.account_info or {}
            box.add_widget(Label(text=f"Conectado como: {user.get('username', '')}", size_hint_y=None, height=34))
            box.add_widget(Label(text=f"Pendientes: {self.controller.pending_sync_count}", size_hint_y=None, height=28))

            def do_sync(_b):
                status.text = "Sincronizando..."
                def worker():
                    res = self.controller.sync_now()
                    Clock.schedule_once(lambda _dt: (setattr(status, "text", res.message), self.list_screen.refresh()))
                threading.Thread(target=worker, daemon=True).start()

            box.add_widget(self.make_btn("Sincronizar ahora", do_sync, accent=True))
            box.add_widget(status)
            popup = Popup(title="Cuenta NoteHurts", content=box, size_hint=(0.92, 0.56))
            box.add_widget(self.make_btn("Cerrar sesión", lambda *_: (self.controller.logout_account(), self.list_screen.refresh(), popup.dismiss())))
            popup.open()
        else:
            srv = TextInput(text=self.controller.server_url, hint_text="https://tu-servidor.ejemplo", multiline=False, size_hint_y=None, height=42)
            usr = TextInput(hint_text="Usuario (o correo para login)", multiline=False, size_hint_y=None, height=42)
            eml = TextInput(hint_text="Correo (solo al crear cuenta)", multiline=False, size_hint_y=None, height=42)
            pw = TextInput(hint_text="Contraseña", password=True, multiline=False, size_hint_y=None, height=42)
            for w in (srv, usr, eml, pw):
                box.add_widget(w)
            popup = Popup(title="Cuenta y sincronización", content=box, size_hint=(0.94, 0.72))

            def do_login(_b):
                status.text = "Iniciando sesión..."
                def worker():
                    ok, msg = self.controller.login_account(srv.text, usr.text, pw.text)
                    Clock.schedule_once(lambda _dt: (setattr(status, "text", msg), self.list_screen.refresh(), popup.dismiss() if ok else None))
                threading.Thread(target=worker, daemon=True).start()

            def do_reg(_b):
                status.text = "Creando cuenta..."
                def worker():
                    ok, msg = self.controller.register_account(srv.text, usr.text, eml.text, pw.text)
                    Clock.schedule_once(lambda _dt: (setattr(status, "text", msg), self.list_screen.refresh(), popup.dismiss() if ok else None))
                threading.Thread(target=worker, daemon=True).start()

            row = BoxLayout(size_hint_y=None, height=46, spacing=8)
            row.add_widget(self.make_btn("Iniciar sesión", do_login, accent=True))
            row.add_widget(self.make_btn("Crear cuenta", do_reg))
            box.add_widget(row)
            box.add_widget(status)
            popup.open()

    def on_stop(self) -> None:
        self.controller.close()


if __name__ == "__main__":
    NoteHurtsAndroidApp().run()
