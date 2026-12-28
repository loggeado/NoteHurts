"""Cliente de escritorio nativo moderno en GTK4 + Libadwaita (Editorial Ink)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import sys
import threading
from typing import Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk, Pango

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from client_core.controller import AppController
from client_core.theme import NOTE_COLOR_TAGS, get_theme
from client_desktop.drawing_canvas_gtk import GtkDrawingPanel
from shared.models import DrawingData, Note, SORT_OPTIONS


def _build_css(theme: dict[str, str]) -> str:
    return f"""
window, .main-bg {{
    background-color: {theme['bg_canvas']};
    color: {theme['text_primary']};
}}
.sidebar-pane {{
    background-color: {theme['bg_sidebar']};
    border-right: 1px solid {theme['border']};
}}
.brand-title {{
    font-size: 19px;
    font-weight: 800;
    letter-spacing: -0.02em;
    color: {theme['text_primary']};
}}
.brand-dot {{
    color: {theme['accent']};
}}
.section-label {{
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.08em;
    color: {theme['text_muted']};
    padding: 10px 14px 4px 14px;
}}
.note-row {{
    background: transparent;
    border-radius: 10px;
    padding: 10px 12px;
    margin: 2px 8px;
    border: 1px solid transparent;
}}
.note-row:hover {{
    background-color: {theme['bg_hover']};
}}
.note-row:selected {{
    background-color: {theme['bg_surface']};
    border: 1px solid {theme['border_strong']};
}}
.note-row-title {{
    font-weight: 700;
    font-size: 14px;
    color: {theme['text_primary']};
}}
.note-row-preview {{
    font-size: 12px;
    color: {theme['text_secondary']};
}}
.note-row-meta {{
    font-size: 11px;
    color: {theme['text_muted']};
}}
.badge-pin {{
    color: {theme['pin']};
    background-color: {theme['pin_soft']};
    border-radius: 6px;
    padding: 1px 6px;
    font-size: 10px;
    font-weight: 700;
}}
.badge-draw {{
    color: {theme['accent']};
    background-color: {theme['accent_soft']};
    border-radius: 6px;
    padding: 1px 6px;
    font-size: 10px;
    font-weight: 700;
}}
.editor-toolbar {{
    background-color: {theme['bg_canvas']};
    border-bottom: 1px solid {theme['border']};
}}
.editor-sheet {{
    background-color: {theme['bg_canvas']};
}}
.title-entry {{
    font-size: 26px;
    font-weight: 800;
    letter-spacing: -0.02em;
    background: transparent;
    border: none;
    box-shadow: none;
    color: {theme['text_primary']};
    padding: 4px 0px;
}}
.body-textview, .body-textview text {{
    background-color: {theme['bg_canvas']};
    color: {theme['text_primary']};
    font-size: 15px;
}}
.accent-btn {{
    background-color: {theme['accent']};
    color: {theme['accent_text']};
    border: none;
    border-radius: 8px;
    padding: 6px 13px;
    font-weight: 600;
}}
.accent-btn:hover {{
    background-color: {theme['accent_hover']};
}}
.flat-action {{
    background: transparent;
    border: 1px solid {theme['border']};
    border-radius: 8px;
    padding: 5px 10px;
    color: {theme['text_primary']};
    font-weight: 500;
}}
.flat-action:hover {{
    background-color: {theme['bg_hover']};
    border-color: {theme['border_strong']};
}}
.pin-active {{
    background-color: {theme['pin_soft']};
    border-color: {theme['pin']};
    color: {theme['pin']};
}}
.tool-chip {{
    background: {theme['bg_surface']};
    border: 1px solid {theme['border']};
    border-radius: 8px;
    padding: 5px 10px;
    color: {theme['text_primary']};
}}
.tool-chip:checked {{
    background-color: {theme['accent']};
    border-color: {theme['accent']};
    color: {theme['accent_text']};
    font-weight: 700;
}}
.drawing-toolbar, .color-bar {{
    background-color: {theme['bg_sidebar']};
    border-bottom: 1px solid {theme['border']};
}}
.canvas-frame {{
    border: 1px solid {theme['border_strong']};
    border-radius: 10px;
    overflow: hidden;
}}
.status-bar {{
    background-color: {theme['bg_sidebar']};
    border-top: 1px solid {theme['border']};
    font-size: 12px;
    color: {theme['text_secondary']};
}}
.muted-label {{
    color: {theme['text_muted']};
    font-size: 12px;
}}
.search-input {{
    background-color: {theme['bg_surface']};
    border: 1px solid {theme['border']};
    border-radius: 9px;
    padding: 6px 10px;
    color: {theme['text_primary']};
}}
.card-surface {{
    background-color: {theme['bg_surface']};
    border: 1px solid {theme['border']};
    border-radius: 12px;
    padding: 16px;
}}
"""


def _format_short_date(iso: str) -> str:
    try:
        clean = iso.replace("Z", "+00:00")
        dt = datetime.fromisoformat(clean).astimezone()
        now = datetime.now().astimezone()
        if dt.date() == now.date():
            return dt.strftime("%H:%M")
        if dt.year == now.year:
            return dt.strftime("%d %b")
        return dt.strftime("%d/%m/%Y")
    except Exception:
        return ""


class NoteHurtsWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application, controller: AppController) -> None:
        super().__init__(application=app, title="NoteHurts")
        self.controller = controller
        self.set_default_size(1160, 740)
        self.set_size_request(820, 560)

        self._current_note: Optional[Note] = None
        self._suppress_editor_events = False
        self._autosave_timer_id: Optional[int] = None
        self._css_provider = Gtk.CssProvider()

        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(),
            self._css_provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )
        self._apply_theme()
        self._build_ui()
        self._install_shortcuts()
        self._refresh_note_list(select_first=True)
        self._refresh_account_badge()

    def _apply_theme(self) -> None:
        theme = get_theme(self.controller.theme_name)
        self._css_provider.load_from_string(_build_css(theme))

    def _build_ui(self) -> None:
        root_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        root_box.add_css_class("main-bg")
        self.set_content(root_box)

        # ================== PANEL IZQUIERDO (SIDEBAR) ==================
        sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        sidebar.add_css_class("sidebar-pane")
        sidebar.set_size_request(295, -1)

        # Cabecera de marca + nueva nota
        top_brand = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        top_brand.set_margin_start(14)
        top_brand.set_margin_end(12)
        top_brand.set_margin_top(14)
        top_brand.set_margin_bottom(10)

        brand_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        brand_lbl = Gtk.Label(label="NoteHurts")
        brand_lbl.add_css_class("brand-title")
        dot_lbl = Gtk.Label(label=".")
        dot_lbl.add_css_class("brand-title")
        dot_lbl.add_css_class("brand-dot")
        brand_box.append(brand_lbl)
        brand_box.append(dot_lbl)
        brand_box.set_hexpand(True)
        brand_box.set_halign(Gtk.Align.START)
        top_brand.append(brand_box)

        btn_new = Gtk.Button(label="+ Nueva")
        btn_new.add_css_class("accent-btn")
        btn_new.set_tooltip_text("Crear nota nueva (Ctrl+N)")
        btn_new.connect("clicked", lambda *_: self._create_note())
        top_brand.append(btn_new)
        sidebar.append(top_brand)

        # Búsqueda
        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text("Buscar notas...")
        self.search_entry.add_css_class("search-input")
        self.search_entry.set_margin_start(12)
        self.search_entry.set_margin_end(12)
        self.search_entry.set_margin_bottom(8)
        self.search_entry.connect("search-changed", lambda *_: self._refresh_note_list())
        sidebar.append(self.search_entry)

        # Selector de orden
        sort_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        sort_row.set_margin_start(12)
        sort_row.set_margin_end(12)
        sort_row.set_margin_bottom(6)
        sort_lbl = Gtk.Label(label="Orden:")
        sort_lbl.add_css_class("muted-label")
        sort_row.append(sort_lbl)

        self._sort_keys = [k for k, _ in SORT_OPTIONS]
        sort_labels = Gtk.StringList.new([lbl for _, lbl in SORT_OPTIONS])
        self.sort_dropdown = Gtk.DropDown(model=sort_labels)
        self.sort_dropdown.set_hexpand(True)
        try:
            idx = self._sort_keys.index(self.controller.sort_mode)
        except ValueError:
            idx = 0
        self.sort_dropdown.set_selected(idx)
        self.sort_dropdown.connect("notify::selected", self._on_sort_changed)
        sort_row.append(self.sort_dropdown)
        sidebar.append(sort_row)

        # Lista scrollable de notas
        scroller = Gtk.ScrolledWindow()
        scroller.set_vexpand(True)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.note_listbox = Gtk.ListBox()
        self.note_listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.note_listbox.connect("row-selected", self._on_note_selected)
        scroller.set_child(self.note_listbox)
        sidebar.append(scroller)

        # Pie del sidebar: Cuenta y Tema
        sidebar_footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        sidebar_footer.set_margin_start(12)
        sidebar_footer.set_margin_end(12)
        sidebar_footer.set_margin_top(8)
        sidebar_footer.set_margin_bottom(10)

        self.btn_account = Gtk.Button(label="Cuenta · Local")
        self.btn_account.add_css_class("flat-action")
        self.btn_account.set_hexpand(True)
        self.btn_account.connect("clicked", lambda *_: self._open_account_dialog())
        sidebar_footer.append(self.btn_account)

        self.btn_theme = Gtk.Button(label="Oscuro" if self.controller.theme_name == "light" else "Claro")
        self.btn_theme.add_css_class("flat-action")
        self.btn_theme.set_tooltip_text("Cambiar tema claro/oscuro")
        self.btn_theme.connect("clicked", lambda *_: self._toggle_theme())
        sidebar_footer.append(self.btn_theme)
        sidebar.append(sidebar_footer)

        root_box.append(sidebar)

        # ================== PANEL DERECHO (EDITOR / DIBUJO) ==================
        right_pane = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        right_pane.set_hexpand(True)
        right_pane.set_vexpand(True)

        # Barra de herramientas de la nota
        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        toolbar.add_css_class("editor-toolbar")
        toolbar.set_margin_start(14)
        toolbar.set_margin_end(14)
        toolbar.set_margin_top(10)
        toolbar.set_margin_bottom(10)

        self.btn_undo = Gtk.Button(label="Deshacer")
        self.btn_undo.add_css_class("flat-action")
        self.btn_undo.set_tooltip_text("Deshacer último cambio (Ctrl+Z)")
        self.btn_undo.connect("clicked", lambda *_: self._undo())
        toolbar.append(self.btn_undo)

        self.btn_redo = Gtk.Button(label="Rehacer")
        self.btn_redo.add_css_class("flat-action")
        self.btn_redo.set_tooltip_text("Rehacer cambio (Ctrl+Y)")
        self.btn_redo.connect("clicked", lambda *_: self._redo())
        toolbar.append(self.btn_redo)

        self.btn_save = Gtk.Button(label="Guardar")
        self.btn_save.add_css_class("flat-action")
        self.btn_save.set_tooltip_text("Guardar cambios ahora (Ctrl+S)")
        self.btn_save.connect("clicked", lambda *_: self._save_current_note(show_feedback=True))
        toolbar.append(self.btn_save)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        toolbar.append(spacer)

        self.btn_draw = Gtk.Button(label="Dibujar")
        self.btn_draw.add_css_class("accent-btn")
        self.btn_draw.set_tooltip_text("Abrir menú de dibujo de esta nota (Ctrl+D)")
        self.btn_draw.connect("clicked", lambda *_: self._toggle_drawing_mode())
        toolbar.append(self.btn_draw)

        self.btn_pin = Gtk.Button(label="Fijar")
        self.btn_pin.add_css_class("flat-action")
        self.btn_pin.connect("clicked", lambda *_: self._toggle_pin())
        toolbar.append(self.btn_pin)

        self.btn_delete = Gtk.Button(label="Eliminar")
        self.btn_delete.add_css_class("flat-action")
        self.btn_delete.connect("clicked", lambda *_: self._confirm_delete_note())
        toolbar.append(self.btn_delete)

        right_pane.append(toolbar)

        # Stack: modo texto vs modo dibujo dentro de la nota
        self.mode_stack = Gtk.Stack()
        self.mode_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.mode_stack.set_transition_duration(180)
        self.mode_stack.set_vexpand(True)

        # Hoja de texto
        sheet = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        sheet.add_css_class("editor-sheet")
        sheet.set_margin_start(36)
        sheet.set_margin_end(36)
        sheet.set_margin_top(24)
        sheet.set_margin_bottom(16)

        self.title_entry = Gtk.Entry()
        self.title_entry.set_placeholder_text("Título de la nota...")
        self.title_entry.add_css_class("title-entry")
        self.title_entry.connect("changed", self._on_editor_changed)
        sheet.append(self.title_entry)

        # Fila sutil de metadatos + etiquetas de color
        meta_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.note_meta_label = Gtk.Label(label="")
        self.note_meta_label.add_css_class("muted-label")
        self.note_meta_label.set_halign(Gtk.Align.START)
        self.note_meta_label.set_hexpand(True)
        meta_row.append(self.note_meta_label)

        for hex_tag, label in NOTE_COLOR_TAGS:
            tag_btn = Gtk.Button(label="·" if not hex_tag else "●")
            tag_btn.set_tooltip_text(f"Marca: {label}")
            tag_btn.add_css_class("flat-action")
            if hex_tag:
                prov = Gtk.CssProvider()
                prov.load_from_string(
                    f"button {{ color: {hex_tag}; padding: 2px 7px; border-radius: 12px; }}"
                )
                tag_btn.get_style_context().add_provider(prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            tag_btn.connect("clicked", lambda _, c=hex_tag: self._set_note_color(c))
            meta_row.append(tag_btn)
        sheet.append(meta_row)

        sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        sep.set_margin_top(6)
        sep.set_margin_bottom(8)
        sheet.append(sep)

        body_scroll = Gtk.ScrolledWindow()
        body_scroll.set_vexpand(True)
        self.body_view = Gtk.TextView()
        self.body_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.body_view.add_css_class("body-textview")
        self.body_buffer = self.body_view.get_buffer()
        self.body_buffer.connect("changed", self._on_editor_changed)
        body_scroll.set_child(self.body_view)
        sheet.append(body_scroll)

        self.mode_stack.add_named(sheet, "text")

        # Panel de dibujo dentro de la nota
        self.drawing_panel = GtkDrawingPanel(
            on_save=self._on_drawing_saved,
            on_close=lambda: self.mode_stack.set_visible_child_name("text"),
        )
        self.mode_stack.add_named(self.drawing_panel, "draw")

        # Vista vacía
        empty_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        empty_box.set_valign(Gtk.Align.CENTER)
        empty_box.set_halign(Gtk.Align.CENTER)
        empty_title = Gtk.Label(label="Selecciona o crea una nota")
        empty_title.add_css_class("brand-title")
        empty_sub = Gtk.Label(label="Funciona sin conexión. Sincroniza desde «Cuenta» cuando quieras.")
        empty_sub.add_css_class("muted-label")
        empty_btn = Gtk.Button(label="+ Crear primera nota")
        empty_btn.add_css_class("accent-btn")
        empty_btn.connect("clicked", lambda *_: self._create_note())
        empty_box.append(empty_title)
        empty_box.append(empty_sub)
        empty_box.append(empty_btn)
        self.mode_stack.add_named(empty_box, "empty")

        right_pane.append(self.mode_stack)

        # Barra de estado inferior
        status_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        status_bar.add_css_class("status-bar")
        status_bar.set_margin_start(14)
        status_bar.set_margin_end(14)
        status_bar.set_margin_top(6)
        status_bar.set_margin_bottom(6)

        self.status_label = Gtk.Label(label="Guardado localmente")
        self.status_label.set_halign(Gtk.Align.START)
        self.status_label.set_hexpand(True)
        status_bar.append(self.status_label)

        self.sync_status_label = Gtk.Label(label="Sin conexión (modo local)")
        status_bar.append(self.sync_status_label)

        right_pane.append(status_bar)
        root_box.append(right_pane)

    def _install_shortcuts(self) -> None:
        key_ctrl = Gtk.EventControllerKey.new()
        key_ctrl.connect("key-pressed", self._on_key_pressed)
        self.add_controller(key_ctrl)

    def _on_key_pressed(self, _ctrl, keyval: int, _keycode: int, state: Gdk.ModifierType) -> bool:
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
        if not ctrl:
            return False
        key = Gdk.keyval_name(keyval) or ""
        kl = key.lower()
        if kl == "n":
            self._create_note()
            return True
        if kl == "s":
            if self.mode_stack.get_visible_child_name() == "draw":
                self._on_drawing_saved(self.drawing_panel.canvas.get_drawing_data())
            else:
                self._save_current_note(show_feedback=True)
            return True
        if kl == "z" and shift:
            self._redo()
            return True
        if kl == "z":
            self._undo()
            return True
        if kl == "y":
            self._redo()
            return True
        if kl == "d":
            self._toggle_drawing_mode()
            return True
        if kl == "f":
            self.search_entry.grab_focus()
            return True
        return False

    # -------------------- Gestión de lista de notas --------------------

    def _refresh_note_list(self, select_id: Optional[str] = None, select_first: bool = False) -> None:
        while (child := self.note_listbox.get_first_child()) is not None:
            self.note_listbox.remove(child)

        query = self.search_entry.get_text()
        notes = self.controller.list_notes(query=query)
        target_id = select_id or (self._current_note.id if self._current_note else None)

        pinned = [n for n in notes if n.is_pinned]
        regular = [n for n in notes if not n.is_pinned]

        row_to_select = None

        def add_section(header: str, items: list[Note]) -> None:
            nonlocal row_to_select
            if not items:
                return
            hdr = Gtk.ListBoxRow()
            hdr.set_selectable(False)
            hdr.set_activatable(False)
            hlbl = Gtk.Label(label=header)
            hlbl.set_halign(Gtk.Align.START)
            hlbl.add_css_class("section-label")
            hdr.set_child(hlbl)
            self.note_listbox.append(hdr)

            for note in items:
                row = self._build_note_row(note)
                self.note_listbox.append(row)
                if note.id == target_id:
                    row_to_select = row
                elif select_first and row_to_select is None:
                    row_to_select = row

        add_section("FIJADAS", pinned)
        add_section("TODAS LAS NOTAS" if not pinned else "NOTAS", regular)

        if row_to_select is not None:
            self.note_listbox.select_row(row_to_select)
        elif not notes:
            self._current_note = None
            self.mode_stack.set_visible_child_name("empty")

    def _build_note_row(self, note: Note) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow()
        row.add_css_class("note-row")
        row.note_id = note.id  # type: ignore[attr-defined]

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        if note.color_tag:
            dot = Gtk.Label(label="●")
            prov = Gtk.CssProvider()
            prov.load_from_string(f"label {{ color: {note.color_tag}; font-size: 11px; }}")
            dot.get_style_context().add_provider(prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            top.append(dot)

        title = Gtk.Label(label=note.display_title)
        title.add_css_class("note-row-title")
        title.set_ellipsize(Pango.EllipsizeMode.END)
        title.set_halign(Gtk.Align.START)
        title.set_hexpand(True)
        top.append(title)

        date_lbl = Gtk.Label(label=_format_short_date(note.updated_at))
        date_lbl.add_css_class("note-row-meta")
        top.append(date_lbl)
        box.append(top)

        prev = Gtk.Label(label=note.preview_text)
        prev.add_css_class("note-row-preview")
        prev.set_ellipsize(Pango.EllipsizeMode.END)
        prev.set_halign(Gtk.Align.START)
        box.append(prev)

        if note.is_pinned or note.has_drawing:
            badges = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            badges.set_margin_top(2)
            if note.is_pinned:
                bp = Gtk.Label(label="Fijada")
                bp.add_css_class("badge-pin")
                badges.append(bp)
            if note.has_drawing:
                bd = Gtk.Label(label="Dibujo")
                bd.add_css_class("badge-draw")
                badges.append(bd)
            box.append(badges)

        row.set_child(box)
        return row

    def _on_note_selected(self, _listbox: Gtk.ListBox, row: Optional[Gtk.ListBoxRow]) -> None:
        if row is None or not hasattr(row, "note_id"):
            return
        note_id = row.note_id  # type: ignore[attr-defined]
        if self._current_note and self._current_note.id != note_id:
            self._save_current_note(show_feedback=False)
        note = self.controller.open_note(note_id)
        if note:
            self._load_note_into_editor(note)

    def _load_note_into_editor(self, note: Note) -> None:
        self._suppress_editor_events = True
        self._current_note = note
        self.title_entry.set_text(note.title)
        self.body_buffer.set_text(note.content)
        self.drawing_panel.load_drawing(note.drawing)
        self._update_pin_button(note.is_pinned)
        self._update_undo_redo_buttons()
        self._update_meta_label(note)
        self.mode_stack.set_visible_child_name("text")
        self._suppress_editor_events = False

    def _update_meta_label(self, note: Note) -> None:
        edited = _format_short_date(note.updated_at)
        extra = " · incluye dibujo" if note.has_drawing else ""
        self.note_meta_label.set_text(f"Editada {edited}{extra}")

    def _update_pin_button(self, is_pinned: bool) -> None:
        self.btn_pin.set_label("Desfijar" if is_pinned else "Fijar")
        if is_pinned:
            self.btn_pin.add_css_class("pin-active")
        else:
            self.btn_pin.remove_css_class("pin-active")

    def _update_undo_redo_buttons(self) -> None:
        if not self._current_note:
            self.btn_undo.set_sensitive(False)
            self.btn_redo.set_sensitive(False)
            return
        self.btn_undo.set_sensitive(self.controller.can_undo(self._current_note.id))
        self.btn_redo.set_sensitive(self.controller.can_redo(self._current_note.id))

    # -------------------- Acciones de edición --------------------

    def _create_note(self) -> None:
        if self._current_note:
            self._save_current_note(show_feedback=False)
        note = self.controller.create_note(title="", content="")
        self._refresh_note_list(select_id=note.id)
        self._load_note_into_editor(note)
        self.title_entry.grab_focus()
        self.status_label.set_text("Nueva nota creada")

    def _on_editor_changed(self, *_args) -> None:
        if self._suppress_editor_events or not self._current_note:
            return
        if self._autosave_timer_id is not None:
            GLib.source_remove(self._autosave_timer_id)
        self._autosave_timer_id = GLib.timeout_add(350, self._debounced_save)

    def _debounced_save(self) -> bool:
        self._autosave_timer_id = None
        self._save_current_note(show_feedback=False)
        return False

    def _read_body_text(self) -> str:
        start, end = self.body_buffer.get_bounds()
        return self.body_buffer.get_text(start, end, True)

    def _save_current_note(self, show_feedback: bool = False) -> None:
        if not self._current_note:
            return
        title = self.title_entry.get_text()
        content = self._read_body_text()
        updated = self.controller.update_note_text(self._current_note.id, title, content)
        if updated:
            self._current_note = updated
            self._update_undo_redo_buttons()
            self._update_meta_label(updated)
            self._refresh_note_list(select_id=updated.id)
            self.status_label.set_text("Guardado ✓" if show_feedback else "Guardado localmente")
            self._refresh_account_badge()

    def _undo(self) -> None:
        if self.mode_stack.get_visible_child_name() == "draw":
            self.drawing_panel._do_undo()
            return
        if not self._current_note:
            return
        # Guarda el texto pendiente antes de deshacer si aún no disparó el debounce
        if self._autosave_timer_id is not None:
            GLib.source_remove(self._autosave_timer_id)
            self._autosave_timer_id = None
            self._save_current_note(show_feedback=False)
        restored = self.controller.undo_note(self._current_note.id)
        if restored:
            self._suppress_editor_events = True
            self._current_note = restored
            self.title_entry.set_text(restored.title)
            self.body_buffer.set_text(restored.content)
            self._suppress_editor_events = False
            self._update_undo_redo_buttons()
            self._refresh_note_list(select_id=restored.id)
            self.status_label.set_text("Cambio deshecho")

    def _redo(self) -> None:
        if self.mode_stack.get_visible_child_name() == "draw":
            self.drawing_panel._do_redo()
            return
        if not self._current_note:
            return
        restored = self.controller.redo_note(self._current_note.id)
        if restored:
            self._suppress_editor_events = True
            self._current_note = restored
            self.title_entry.set_text(restored.title)
            self.body_buffer.set_text(restored.content)
            self._suppress_editor_events = False
            self._update_undo_redo_buttons()
            self._refresh_note_list(select_id=restored.id)
            self.status_label.set_text("Cambio rehecho")

    def _toggle_pin(self) -> None:
        if not self._current_note:
            return
        updated = self.controller.toggle_pin(self._current_note.id)
        if updated:
            self._current_note = updated
            self._update_pin_button(updated.is_pinned)
            self._refresh_note_list(select_id=updated.id)
            self.status_label.set_text("Nota fijada arriba" if updated.is_pinned else "Nota desfijada")

    def _set_note_color(self, hex_col: str) -> None:
        if not self._current_note:
            return
        updated = self.controller.set_color_tag(self._current_note.id, hex_col)
        if updated:
            self._current_note = updated
            self._refresh_note_list(select_id=updated.id)

    def _toggle_drawing_mode(self) -> None:
        if not self._current_note:
            return
        if self.mode_stack.get_visible_child_name() == "draw":
            self._on_drawing_saved(self.drawing_panel.canvas.get_drawing_data())
            self.mode_stack.set_visible_child_name("text")
            self.btn_draw.set_label("Dibujar")
        else:
            self._save_current_note(show_feedback=False)
            self.drawing_panel.load_drawing(self._current_note.drawing)
            self.mode_stack.set_visible_child_name("draw")
            self.btn_draw.set_label("Ver texto")

    def _on_drawing_saved(self, drawing_data: DrawingData) -> None:
        if not self._current_note:
            return
        updated = self.controller.save_drawing(self._current_note.id, drawing_data)
        if updated:
            self._current_note = updated
            self._update_meta_label(updated)
            self._refresh_note_list(select_id=updated.id)
            self.status_label.set_text("Dibujo guardado en la nota ✓")
            self._refresh_account_badge()

    def _on_sort_changed(self, dropdown: Gtk.DropDown, _param) -> None:
        idx = dropdown.get_selected()
        if 0 <= idx < len(self._sort_keys):
            self.controller.sort_mode = self._sort_keys[idx]
            self._refresh_note_list()

    def _toggle_theme(self) -> None:
        new_theme = "dark" if self.controller.theme_name == "light" else "light"
        self.controller.theme_name = new_theme
        self._apply_theme()
        self.btn_theme.set_label("Oscuro" if new_theme == "light" else "Claro")

    def _confirm_delete_note(self) -> None:
        if not self._current_note:
            return
        note_id = self._current_note.id
        title = self._current_note.display_title
        dlg = Adw.AlertDialog.new(
            "¿Eliminar esta nota?",
            f"«{title}» se moverá fuera de tu lista local (y se eliminará al sincronizar).",
        )
        dlg.add_response("cancel", "Cancelar")
        dlg.add_response("delete", "Eliminar")
        dlg.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        dlg.set_default_response("cancel")

        def on_resp(_d, response: str):
            if response == "delete":
                self.controller.delete_note(note_id)
                self._current_note = None
                self._refresh_note_list(select_first=True)
                self.status_label.set_text("Nota eliminada")
                self._refresh_account_badge()

        dlg.connect("response", on_resp)
        dlg.present(self)

    # -------------------- Menú de Cuenta y Sincronización --------------------

    def _refresh_account_badge(self) -> None:
        pending = self.controller.pending_sync_count
        if self.controller.is_logged_in:
            user = self.controller.account_info or {}
            name = user.get("username", "Cuenta")
            self.btn_account.set_label(f"Cuenta · {name}")
            if pending:
                self.sync_status_label.set_text(f"{name} · {pending} pendiente{'s' if pending != 1 else ''}")
            else:
                self.sync_status_label.set_text(f"Sincronizado ({name})")
        else:
            self.btn_account.set_label("Cuenta · Local")
            self.sync_status_label.set_text(f"Modo local · {pending} nota{'s' if pending != 1 else ''} local{'es' if pending != 1 else ''}")

    def _open_account_dialog(self) -> None:
        dlg = Gtk.Window(title="Cuenta y sincronización", transient_for=self, modal=True)
        dlg.set_default_size(460, 480)
        container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        container.set_margin_start(22)
        container.set_margin_end(22)
        container.set_margin_top(20)
        container.set_margin_bottom(20)
        container.add_css_class("main-bg")
        dlg.set_child(container)

        heading = Gtk.Label(label="Cuenta NoteHurts")
        heading.add_css_class("brand-title")
        heading.set_halign(Gtk.Align.START)
        container.append(heading)

        feedback = Gtk.Label(label="")
        feedback.set_wrap(True)
        feedback.set_halign(Gtk.Align.START)
        feedback.add_css_class("muted-label")

        if self.controller.is_logged_in:
            user = self.controller.account_info or {}
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            card.add_css_class("card-surface")
            card.append(Gtk.Label(label=f"Usuario: {user.get('username', '')}", halign=Gtk.Align.START))
            card.append(Gtk.Label(label=f"Correo: {user.get('email', '')}", halign=Gtk.Align.START))
            card.append(Gtk.Label(label=f"Servidor: {self.controller.server_url}", halign=Gtk.Align.START))
            card.append(Gtk.Label(label=f"Notas pendientes de subir: {self.controller.pending_sync_count}", halign=Gtk.Align.START))
            last_sync = self.controller.last_sync_at or "Nunca"
            card.append(Gtk.Label(label=f"Última sincronización: {last_sync}", halign=Gtk.Align.START))
            container.append(card)

            btn_sync = Gtk.Button(label="Sincronizar todas las notas ahora")
            btn_sync.add_css_class("accent-btn")

            def run_sync(*_):
                btn_sync.set_sensitive(False)
                feedback.set_text("Sincronizando con el servidor...")

                def worker():
                    res = self.controller.sync_now()

                    def done():
                        btn_sync.set_sensitive(True)
                        feedback.set_text(res.message)
                        self._refresh_note_list()
                        self._refresh_account_badge()
                        return False

                    GLib.idle_add(done)

                threading.Thread(target=worker, daemon=True).start()

            btn_sync.connect("clicked", run_sync)
            container.append(btn_sync)

            btn_backup = Gtk.Button(label="Exportar copia local (JSON)")
            btn_backup.add_css_class("flat-action")
            btn_backup.connect("clicked", lambda *_: self._export_backup_dialog(dlg, feedback))
            container.append(btn_backup)

            btn_logout = Gtk.Button(label="Cerrar sesión (mantener notas locales)")
            btn_logout.add_css_class("flat-action")

            def do_logout(*_):
                self.controller.logout_account()
                self._refresh_account_badge()
                dlg.close()

            btn_logout.connect("clicked", do_logout)
            container.append(btn_logout)
            container.append(feedback)
        else:
            sub = Gtk.Label(
                label="Tus notas funcionan siempre sin conexión. Crea una cuenta o inicia sesión para subirlas y sincronizarlas entre tus dispositivos."
            )
            sub.set_wrap(True)
            sub.set_halign(Gtk.Align.START)
            sub.add_css_class("muted-label")
            container.append(sub)

            srv_entry = Gtk.Entry()
            srv_entry.set_placeholder_text("https://tu-servidor.ejemplo")
            srv_entry.set_text(self.controller.server_url)
            container.append(Gtk.Label(label="URL del servidor", halign=Gtk.Align.START))
            container.append(srv_entry)

            notebook = Gtk.Notebook()

            # Tab Iniciar sesión
            login_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            login_box.set_margin_top(12)
            login_user = Gtk.Entry(placeholder_text="Usuario o correo")
            login_pw = Gtk.PasswordEntry()
            login_pw.set_property("placeholder-text", "Contraseña")
            login_btn = Gtk.Button(label="Iniciar sesión y sincronizar")
            login_btn.add_css_class("accent-btn")
            login_box.append(login_user)
            login_box.append(login_pw)
            login_box.append(login_btn)
            notebook.append_page(login_box, Gtk.Label(label="Iniciar sesión"))

            # Tab Crear cuenta
            reg_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            reg_box.set_margin_top(12)
            reg_user = Gtk.Entry(placeholder_text="Nombre de usuario (3-32 caracteres)")
            reg_email = Gtk.Entry(placeholder_text="Correo electrónico")
            reg_pw = Gtk.PasswordEntry()
            reg_pw.set_property("placeholder-text", "Contraseña (mín. 8 caracteres)")
            reg_btn = Gtk.Button(label="Crear cuenta y subir notas")
            reg_btn.add_css_class("accent-btn")
            reg_box.append(reg_user)
            reg_box.append(reg_email)
            reg_box.append(reg_pw)
            reg_box.append(reg_btn)
            notebook.append_page(reg_box, Gtk.Label(label="Crear cuenta"))

            container.append(notebook)
            container.append(feedback)

            btn_backup = Gtk.Button(label="Exportar copia local (JSON)")
            btn_backup.add_css_class("flat-action")
            btn_backup.connect("clicked", lambda *_: self._export_backup_dialog(dlg, feedback))
            container.append(btn_backup)

            def do_login(*_):
                login_btn.set_sensitive(False)
                feedback.set_text("Conectando...")
                url = srv_entry.get_text()
                ident = login_user.get_text()
                pw = login_pw.get_text()

                def worker():
                    ok, msg = self.controller.login_account(url, ident, pw)

                    def done():
                        login_btn.set_sensitive(True)
                        feedback.set_text(msg)
                        if ok:
                            self._refresh_note_list()
                            self._refresh_account_badge()
                            dlg.close()
                        return False

                    GLib.idle_add(done)

                threading.Thread(target=worker, daemon=True).start()

            def do_register(*_):
                reg_btn.set_sensitive(False)
                feedback.set_text("Creando cuenta...")
                url = srv_entry.get_text()
                usr = reg_user.get_text()
                eml = reg_email.get_text()
                pw = reg_pw.get_text()

                def worker():
                    ok, msg = self.controller.register_account(url, usr, eml, pw)

                    def done():
                        reg_btn.set_sensitive(True)
                        feedback.set_text(msg)
                        if ok:
                            self._refresh_note_list()
                            self._refresh_account_badge()
                            dlg.close()
                        return False

                    GLib.idle_add(done)

                threading.Thread(target=worker, daemon=True).start()

            login_btn.connect("clicked", do_login)
            reg_btn.connect("clicked", do_register)

        dlg.present()

    def _export_backup_dialog(self, parent: Gtk.Window, feedback: Gtk.Label) -> None:
        fd = Gtk.FileDialog.new()
        fd.set_title("Guardar copia de seguridad de NoteHurts")
        fd.set_initial_name("notehurts-respaldo.json")

        def finish(d, res):
            try:
                gfile = d.save_finish(res)
                if gfile and gfile.get_path():
                    count = self.controller.export_backup(gfile.get_path())
                    feedback.set_text(f"Respaldo guardado ({count} notas).")
            except Exception as exc:
                feedback.set_text(f"No se pudo exportar: {exc}")

        fd.save(parent, None, finish)


class NoteHurtsGtkApp(Adw.Application):
    def __init__(self) -> None:
        super().__init__(application_id="org.notehurts.desktop")
        self.controller = AppController()

    def do_activate(self) -> None:
        win = self.props.active_window
        if not win:
            win = NoteHurtsWindow(self, self.controller)
        win.present()

    def do_shutdown(self) -> None:
        self.controller.close()
        Adw.Application.do_shutdown(self)


def run_gtk4() -> int:
    app = NoteHurtsGtkApp()
    return app.run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(run_gtk4())
