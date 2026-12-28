"""Cliente de escritorio Tkinter estilizado (Windows .exe y Linux fallback)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Optional

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from client_core.controller import AppController
from client_core.theme import NOTE_COLOR_TAGS, get_theme
from client_desktop.drawing_canvas_tk import TkDrawingPanel
from shared.models import DrawingData, Note, SORT_OPTIONS


def _short_date(iso: str) -> str:
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone()
        now = datetime.now().astimezone()
        return dt.strftime("%H:%M") if dt.date() == now.date() else dt.strftime("%d/%m/%Y")
    except Exception:
        return ""


class NoteHurtsTkApp:
    def __init__(self) -> None:
        self.controller = AppController()
        self.theme = get_theme(self.controller.theme_name)
        self.root = tk.Tk()
        self.root.title("NoteHurts")
        self.root.geometry("1120x720")
        self.root.minsize(820, 540)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        self._current_note: Optional[Note] = None
        self._suppress = False
        self._save_job: Optional[str] = None
        self._mode = "text"
        self._note_id_order: list[str] = []

        self._build_ui()
        self._bind_shortcuts()
        self._refresh_list(select_first=True)
        self._refresh_account_label()

    def _build_ui(self) -> None:
        t = self.theme
        self.root.configure(bg=t["bg_canvas"])

        self._main_pane = tk.PanedWindow(self.root, orient="horizontal", sashwidth=1, bg=t["border"], bd=0)
        self._main_pane.pack(fill="both", expand=True)

        # ---- Sidebar ----
        self._sidebar = tk.Frame(self._main_pane, bg=t["bg_sidebar"], width=290)
        self._sidebar.pack_propagate(False)
        self._main_pane.add(self._sidebar, minsize=250)

        head = tk.Frame(self._sidebar, bg=t["bg_sidebar"], padx=14, pady=14)
        head.pack(fill="x")
        brand = tk.Frame(head, bg=t["bg_sidebar"])
        brand.pack(side="left")
        tk.Label(brand, text="NoteHurts", bg=t["bg_sidebar"], fg=t["text_primary"], font=("Segoe UI", 16, "bold")).pack(side="left")
        tk.Label(brand, text=".", bg=t["bg_sidebar"], fg=t["accent"], font=("Segoe UI", 16, "bold")).pack(side="left")
        tk.Button(
            head,
            text="+ Nueva",
            relief="flat",
            bd=0,
            bg=t["accent"],
            fg=t["accent_text"],
            padx=12,
            pady=5,
            cursor="hand2",
            font=("Segoe UI", 9, "bold"),
            command=self._create_note,
        ).pack(side="right")

        # Búsqueda
        self._search_var = tk.StringVar()
        self._search_var.trace_add("write", lambda *_: self._refresh_list())
        search_frame = tk.Frame(self._sidebar, bg=t["bg_surface"], highlightbackground=t["border"], highlightthickness=1)
        search_frame.pack(fill="x", padx=12, pady=(0, 8))
        tk.Entry(
            search_frame,
            textvariable=self._search_var,
            bg=t["bg_surface"],
            fg=t["text_primary"],
            insertbackground=t["text_primary"],
            relief="flat",
            bd=6,
            font=("Segoe UI", 10),
        ).pack(fill="x")

        # Orden
        sort_row = tk.Frame(self._sidebar, bg=t["bg_sidebar"], padx=12, pady=4)
        sort_row.pack(fill="x")
        tk.Label(sort_row, text="Orden:", bg=t["bg_sidebar"], fg=t["text_muted"], font=("Segoe UI", 9)).pack(side="left")
        self._sort_map = {lbl: key for key, lbl in SORT_OPTIONS}
        rev_map = {key: lbl for key, lbl in SORT_OPTIONS}
        self._sort_var = tk.StringVar(value=rev_map.get(self.controller.sort_mode, SORT_OPTIONS[0][1]))
        sort_combo = ttk.Combobox(
            sort_row,
            textvariable=self._sort_var,
            values=[lbl for _, lbl in SORT_OPTIONS],
            state="readonly",
        )
        sort_combo.pack(side="left", fill="x", expand=True, padx=(6, 0))
        sort_combo.bind("<<ComboboxSelected>>", self._on_sort_change)

        # Lista scrollable de notas
        list_holder = tk.Frame(self._sidebar, bg=t["bg_sidebar"])
        list_holder.pack(fill="both", expand=True, padx=8, pady=6)
        self._notes_canvas = tk.Canvas(list_holder, bg=t["bg_sidebar"], highlightthickness=0)
        scrollbar = ttk.Scrollbar(list_holder, orient="vertical", command=self._notes_canvas.yview)
        self._notes_inner = tk.Frame(self._notes_canvas, bg=t["bg_sidebar"])
        self._notes_inner.bind(
            "<Configure>",
            lambda _e: self._notes_canvas.configure(scrollregion=self._notes_canvas.bbox("all")),
        )
        self._notes_window = self._notes_canvas.create_window((0, 0), window=self._notes_inner, anchor="nw")
        self._notes_canvas.bind(
            "<Configure>",
            lambda e: self._notes_canvas.itemconfigure(self._notes_window, width=e.width),
        )
        self._notes_canvas.configure(yscrollcommand=scrollbar.set)
        self._notes_canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        # Pie del sidebar
        foot = tk.Frame(self._sidebar, bg=t["bg_sidebar"], padx=10, pady=10)
        foot.pack(fill="x")
        self._account_btn = tk.Button(
            foot,
            text="Cuenta · Local",
            relief="flat",
            bd=1,
            bg=t["bg_surface"],
            fg=t["text_primary"],
            padx=10,
            pady=5,
            cursor="hand2",
            command=self._open_account_dialog,
        )
        self._account_btn.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self._theme_btn = tk.Button(
            foot,
            text="Oscuro" if self.controller.theme_name == "light" else "Claro",
            relief="flat",
            bd=1,
            bg=t["bg_surface"],
            fg=t["text_primary"],
            padx=10,
            pady=5,
            cursor="hand2",
            command=self._toggle_theme,
        )
        self._theme_btn.pack(side="right")

        # ---- Panel derecho ----
        self._right = tk.Frame(self._main_pane, bg=t["bg_canvas"])
        self._main_pane.add(self._right, minsize=460)

        # Toolbar superior
        self._toolbar = tk.Frame(self._right, bg=t["bg_canvas"], padx=14, pady=10, highlightbackground=t["border"], highlightthickness=1)
        self._toolbar.pack(fill="x")

        self._btn_undo = self._make_tb_btn("Deshacer", self._undo)
        self._btn_undo.pack(side="left", padx=2)
        self._btn_redo = self._make_tb_btn("Rehacer", self._redo)
        self._btn_redo.pack(side="left", padx=2)
        self._btn_save = self._make_tb_btn("Guardar", lambda: self._save_current(True))
        self._btn_save.pack(side="left", padx=2)

        self._btn_delete = self._make_tb_btn("Eliminar", self._delete_note)
        self._btn_delete.pack(side="right", padx=2)
        self._btn_pin = self._make_tb_btn("Fijar", self._toggle_pin)
        self._btn_pin.pack(side="right", padx=2)
        self._btn_draw = tk.Button(
            self._toolbar,
            text="Dibujar",
            relief="flat",
            bd=0,
            bg=t["accent"],
            fg=t["accent_text"],
            padx=12,
            pady=5,
            cursor="hand2",
            font=("Segoe UI", 9, "bold"),
            command=self._toggle_draw_mode,
        )
        self._btn_draw.pack(side="right", padx=4)

        # Contenedor intercambiable texto / dibujo
        self._content_area = tk.Frame(self._right, bg=t["bg_canvas"])
        self._content_area.pack(fill="both", expand=True)

        self._text_frame = tk.Frame(self._content_area, bg=t["bg_canvas"], padx=34, pady=20)
        self._text_frame.pack(fill="both", expand=True)

        self._title_var = tk.StringVar()
        self._title_var.trace_add("write", lambda *_: self._schedule_save())
        self._title_entry = tk.Entry(
            self._text_frame,
            textvariable=self._title_var,
            bg=t["bg_canvas"],
            fg=t["text_primary"],
            insertbackground=t["text_primary"],
            relief="flat",
            font=("Segoe UI", 22, "bold"),
        )
        self._title_entry.pack(fill="x", pady=(0, 6))

        meta_row = tk.Frame(self._text_frame, bg=t["bg_canvas"])
        meta_row.pack(fill="x", pady=(0, 10))
        self._meta_lbl = tk.Label(meta_row, text="", bg=t["bg_canvas"], fg=t["text_muted"], font=("Segoe UI", 9))
        self._meta_lbl.pack(side="left")

        for hex_tag, _lbl in reversed(NOTE_COLOR_TAGS):
            tk.Button(
                meta_row,
                text="·" if not hex_tag else "●",
                fg=hex_tag or t["text_muted"],
                bg=t["bg_canvas"],
                relief="flat",
                bd=0,
                cursor="hand2",
                font=("Segoe UI", 11, "bold"),
                command=lambda c=hex_tag: self._set_color_tag(c),
            ).pack(side="right", padx=2)

        tk.Frame(self._text_frame, bg=t["border"], height=1).pack(fill="x", pady=(0, 12))

        self._body_text = tk.Text(
            self._text_frame,
            bg=t["bg_canvas"],
            fg=t["text_primary"],
            insertbackground=t["text_primary"],
            relief="flat",
            wrap="word",
            font=("Segoe UI", 11),
            spacing1=3,
            spacing2=2,
            undo=False,  # Usamos la pila unificada del controlador
        )
        self._body_text.pack(fill="both", expand=True)
        self._body_text.bind("<KeyRelease>", lambda _e: self._schedule_save())

        self._drawing_panel = TkDrawingPanel(
            self._content_area,
            self.controller.theme_name,
            on_save=self._on_drawing_saved,
            on_close=self._show_text_mode,
        )

        # Barra de estado
        self._status_bar = tk.Frame(self._right, bg=t["bg_sidebar"], padx=14, pady=5)
        self._status_bar.pack(fill="x", side="bottom")
        self._status_lbl = tk.Label(self._status_bar, text="Guardado localmente", bg=t["bg_sidebar"], fg=t["text_secondary"], font=("Segoe UI", 9))
        self._status_lbl.pack(side="left")
        self._sync_lbl = tk.Label(self._status_bar, text="Modo local", bg=t["bg_sidebar"], fg=t["text_muted"], font=("Segoe UI", 9))
        self._sync_lbl.pack(side="right")

    def _make_tb_btn(self, text: str, cmd) -> tk.Button:
        t = self.theme
        return tk.Button(
            self._toolbar,
            text=text,
            relief="flat",
            bd=1,
            bg=t["bg_surface"],
            fg=t["text_primary"],
            padx=10,
            pady=4,
            cursor="hand2",
            font=("Segoe UI", 9),
            command=cmd,
        )

    def _bind_shortcuts(self) -> None:
        self.root.bind("<Control-n>", lambda _e: self._create_note())
        self.root.bind("<Control-s>", lambda _e: self._save_shortcut())
        self.root.bind("<Control-z>", lambda _e: self._undo())
        self.root.bind("<Control-y>", lambda _e: self._redo())
        self.root.bind("<Control-Shift-Z>", lambda _e: self._redo())
        self.root.bind("<Control-d>", lambda _e: self._toggle_draw_mode())

    def _save_shortcut(self) -> None:
        if self._mode == "draw":
            self._on_drawing_saved(self._drawing_panel.drawing_data)
        else:
            self._save_current(True)

    # -------------------- Lista y selección --------------------

    def _refresh_list(self, select_id: Optional[str] = None, select_first: bool = False) -> None:
        for w in self._notes_inner.winfo_children():
            w.destroy()

        t = self.theme
        notes = self.controller.list_notes(query=self._search_var.get())
        target_id = select_id or (self._current_note.id if self._current_note else None)
        pinned = [n for n in notes if n.is_pinned]
        regular = [n for n in notes if not n.is_pinned]

        def render_group(label: str, items: list[Note]) -> None:
            if not items:
                return
            tk.Label(
                self._notes_inner,
                text=label,
                bg=t["bg_sidebar"],
                fg=t["text_muted"],
                font=("Segoe UI", 8, "bold"),
                anchor="w",
            ).pack(fill="x", padx=8, pady=(8, 3))
            for n in items:
                selected = n.id == target_id
                bg = t["bg_surface"] if selected else t["bg_sidebar"]
                bd_col = t["border_strong"] if selected else t["bg_sidebar"]
                card = tk.Frame(self._notes_inner, bg=bg, highlightbackground=bd_col, highlightthickness=1, padx=10, pady=8, cursor="hand2")
                card.pack(fill="x", padx=4, pady=2)

                top = tk.Frame(card, bg=bg)
                top.pack(fill="x")
                title_prefix = "● " if n.color_tag else ""
                lbl_t = tk.Label(
                    top,
                    text=f"{title_prefix}{n.display_title[:28]}",
                    bg=bg,
                    fg=t["text_primary"],
                    font=("Segoe UI", 10, "bold"),
                    anchor="w",
                )
                lbl_t.pack(side="left", fill="x", expand=True)
                lbl_d = tk.Label(top, text=_short_date(n.updated_at), bg=bg, fg=t["text_muted"], font=("Segoe UI", 8))
                lbl_d.pack(side="right")

                lbl_p = tk.Label(card, text=n.preview_text[:52], bg=bg, fg=t["text_secondary"], font=("Segoe UI", 9), anchor="w")
                lbl_p.pack(fill="x", pady=(2, 0))

                if n.is_pinned or n.has_drawing:
                    tags = []
                    if n.is_pinned:
                        tags.append("Fijada")
                    if n.has_drawing:
                        tags.append("Dibujo")
                    lbl_b = tk.Label(card, text=" · ".join(tags), bg=bg, fg=t["accent"], font=("Segoe UI", 8, "bold"), anchor="w")
                    lbl_b.pack(fill="x", pady=(2, 0))

                for widget in (card, top, lbl_t, lbl_d, lbl_p):
                    widget.bind("<Button-1>", lambda _e, nid=n.id: self._select_note(nid))

        render_group("FIJADAS", pinned)
        render_group("NOTAS" if pinned else "TODAS LAS NOTAS", regular)

        if select_first and not target_id and notes:
            self._select_note(notes[0].id)

    def _select_note(self, note_id: str) -> None:
        if self._current_note and self._current_note.id != note_id:
            self._save_current(False)
        note = self.controller.open_note(note_id)
        if not note:
            return
        self._suppress = True
        self._current_note = note
        self._title_var.set(note.title)
        self._body_text.delete("1.0", "end")
        self._body_text.insert("1.0", note.content)
        self._drawing_panel.load_drawing(note.drawing)
        self._suppress = False
        self._update_meta(note)
        self._btn_pin.configure(text="Desfijar" if note.is_pinned else "Fijar")
        self._show_text_mode()
        self._refresh_list(select_id=note.id)

    def _update_meta(self, note: Note) -> None:
        extra = " · incluye dibujo" if note.has_drawing else ""
        self._meta_lbl.configure(text=f"Editada {_short_date(note.updated_at)}{extra}")

    # -------------------- Edición --------------------

    def _create_note(self) -> None:
        if self._current_note:
            self._save_current(False)
        note = self.controller.create_note()
        self._select_note(note.id)
        self._title_entry.focus_set()
        self._status_lbl.configure(text="Nueva nota creada")

    def _schedule_save(self) -> None:
        if self._suppress or not self._current_note:
            return
        if self._save_job is not None:
            self.root.after_cancel(self._save_job)
        self._save_job = self.root.after(380, lambda: self._save_current(False))

    def _save_current(self, feedback: bool) -> None:
        self._save_job = None
        if not self._current_note:
            return
        title = self._title_var.get()
        content = self._body_text.get("1.0", "end-1c")
        updated = self.controller.update_note_text(self._current_note.id, title, content)
        if updated:
            self._current_note = updated
            self._update_meta(updated)
            self._refresh_list(select_id=updated.id)
            self._status_lbl.configure(text="Guardado ✓" if feedback else "Guardado localmente")
            self._refresh_account_label()

    def _undo(self) -> None:
        if self._mode == "draw":
            self._drawing_panel.undo()
            return
        if not self._current_note:
            return
        if self._save_job is not None:
            self.root.after_cancel(self._save_job)
            self._save_current(False)
        restored = self.controller.undo_note(self._current_note.id)
        if restored:
            self._suppress = True
            self._current_note = restored
            self._title_var.set(restored.title)
            self._body_text.delete("1.0", "end")
            self._body_text.insert("1.0", restored.content)
            self._suppress = False
            self._refresh_list(select_id=restored.id)
            self._status_lbl.configure(text="Cambio deshecho")

    def _redo(self) -> None:
        if self._mode == "draw":
            self._drawing_panel.redo()
            return
        if not self._current_note:
            return
        restored = self.controller.redo_note(self._current_note.id)
        if restored:
            self._suppress = True
            self._current_note = restored
            self._title_var.set(restored.title)
            self._body_text.delete("1.0", "end")
            self._body_text.insert("1.0", restored.content)
            self._suppress = False
            self._refresh_list(select_id=restored.id)
            self._status_lbl.configure(text="Cambio rehecho")

    def _toggle_pin(self) -> None:
        if not self._current_note:
            return
        updated = self.controller.toggle_pin(self._current_note.id)
        if updated:
            self._current_note = updated
            self._btn_pin.configure(text="Desfijar" if updated.is_pinned else "Fijar")
            self._refresh_list(select_id=updated.id)

    def _set_color_tag(self, hex_tag: str) -> None:
        if not self._current_note:
            return
        updated = self.controller.set_color_tag(self._current_note.id, hex_tag)
        if updated:
            self._current_note = updated
            self._refresh_list(select_id=updated.id)

    def _toggle_draw_mode(self) -> None:
        if not self._current_note:
            return
        if self._mode == "draw":
            self._on_drawing_saved(self._drawing_panel.drawing_data)
            self._show_text_mode()
        else:
            self._save_current(False)
            self._drawing_panel.load_drawing(self._current_note.drawing)
            self._text_frame.pack_forget()
            self._drawing_panel.pack(fill="both", expand=True)
            self._mode = "draw"
            self._btn_draw.configure(text="Ver texto")

    def _show_text_mode(self) -> None:
        self._drawing_panel.pack_forget()
        self._text_frame.pack(fill="both", expand=True)
        self._mode = "text"
        self._btn_draw.configure(text="Dibujar")

    def _on_drawing_saved(self, drawing: DrawingData) -> None:
        if not self._current_note:
            return
        updated = self.controller.save_drawing(self._current_note.id, drawing)
        if updated:
            self._current_note = updated
            self._update_meta(updated)
            self._refresh_list(select_id=updated.id)
            self._status_lbl.configure(text="Dibujo guardado ✓")
            self._refresh_account_label()

    def _delete_note(self) -> None:
        if not self._current_note:
            return
        if messagebox.askyesno("Eliminar nota", f"¿Eliminar «{self._current_note.display_title}»?"):
            self.controller.delete_note(self._current_note.id)
            self._current_note = None
            self._refresh_list(select_first=True)
            self._refresh_account_label()

    def _on_sort_change(self, _e) -> None:
        key = self._sort_map.get(self._sort_var.get(), "updated_desc")
        self.controller.sort_mode = key
        self._refresh_list()

    def _toggle_theme(self) -> None:
        new_theme = "dark" if self.controller.theme_name == "light" else "light"
        self.controller.theme_name = new_theme
        self.theme = get_theme(new_theme)
        self._main_pane.destroy()
        self._build_ui()
        self._refresh_list(select_id=self._current_note.id if self._current_note else None)
        if self._current_note:
            self._select_note(self._current_note.id)
        self._refresh_account_label()

    # -------------------- Cuenta y sincronización --------------------

    def _refresh_account_label(self) -> None:
        pending = self.controller.pending_sync_count
        if self.controller.is_logged_in:
            user = self.controller.account_info or {}
            name = user.get("username", "Cuenta")
            self._account_btn.configure(text=f"Cuenta · {name}")
            self._sync_lbl.configure(text=f"{name} · {pending} pend." if pending else f"Sincronizado ({name})")
        else:
            self._account_btn.configure(text="Cuenta · Local")
            self._sync_lbl.configure(text=f"Modo local · {pending} nota{'s' if pending != 1 else ''}")

    def _open_account_dialog(self) -> None:
        t = self.theme
        win = tk.Toplevel(self.root)
        win.title("Cuenta y sincronización")
        win.geometry("430x460")
        win.configure(bg=t["bg_canvas"])
        win.transient(self.root)
        win.grab_set()

        pad = tk.Frame(win, bg=t["bg_canvas"], padx=22, pady=18)
        pad.pack(fill="both", expand=True)
        tk.Label(pad, text="Cuenta NoteHurts", bg=t["bg_canvas"], fg=t["text_primary"], font=("Segoe UI", 15, "bold")).pack(anchor="w", pady=(0, 8))

        feedback = tk.Label(pad, text="", bg=t["bg_canvas"], fg=t["text_secondary"], wraplength=380, justify="left")

        if self.controller.is_logged_in:
            user = self.controller.account_info or {}
            card = tk.Frame(pad, bg=t["bg_surface"], highlightbackground=t["border"], highlightthickness=1, padx=12, pady=12)
            card.pack(fill="x", pady=8)
            for line in (
                f"Usuario: {user.get('username', '')}",
                f"Correo: {user.get('email', '')}",
                f"Servidor: {self.controller.server_url}",
                f"Pendientes: {self.controller.pending_sync_count}",
                f"Última sync: {self.controller.last_sync_at or 'Nunca'}",
            ):
                tk.Label(card, text=line, bg=t["bg_surface"], fg=t["text_primary"], anchor="w").pack(fill="x", pady=2)

            def do_sync():
                feedback.configure(text="Sincronizando...")
                def worker():
                    res = self.controller.sync_now()
                    win.after(0, lambda: (feedback.configure(text=res.message), self._refresh_list(), self._refresh_account_label()))
                threading.Thread(target=worker, daemon=True).start()

            tk.Button(pad, text="Sincronizar todas las notas ahora", bg=t["accent"], fg=t["accent_text"], relief="flat", pady=8, cursor="hand2", command=do_sync).pack(fill="x", pady=6)
            tk.Button(pad, text="Exportar respaldo JSON", bg=t["bg_surface"], fg=t["text_primary"], relief="flat", bd=1, pady=6, command=lambda: self._export_backup(feedback)).pack(fill="x", pady=4)
            tk.Button(pad, text="Cerrar sesión", bg=t["bg_surface"], fg=t["danger"], relief="flat", bd=1, pady=6, command=lambda: (self.controller.logout_account(), self._refresh_account_label(), win.destroy())).pack(fill="x", pady=4)
            feedback.pack(anchor="w", pady=8)
        else:
            tk.Label(pad, text="URL del servidor", bg=t["bg_canvas"], fg=t["text_secondary"]).pack(anchor="w")
            srv_var = tk.StringVar(value=self.controller.server_url)
            tk.Entry(pad, textvariable=srv_var, bg=t["bg_surface"], fg=t["text_primary"], relief="solid", bd=1).pack(fill="x", pady=(2, 10))

            nb = ttk.Notebook(pad)
            nb.pack(fill="both", expand=True)

            # Login tab
            tab_login = tk.Frame(nb, bg=t["bg_canvas"], padx=8, pady=10)
            tk.Label(tab_login, text="Usuario o correo", bg=t["bg_canvas"], fg=t["text_secondary"]).pack(anchor="w")
            l_id = tk.Entry(tab_login, bg=t["bg_surface"], fg=t["text_primary"], relief="solid", bd=1)
            l_id.pack(fill="x", pady=(2, 6))
            tk.Label(tab_login, text="Contraseña", bg=t["bg_canvas"], fg=t["text_secondary"]).pack(anchor="w")
            l_pw = tk.Entry(tab_login, show="•", bg=t["bg_surface"], fg=t["text_primary"], relief="solid", bd=1)
            l_pw.pack(fill="x", pady=(2, 10))

            def do_login():
                feedback.configure(text="Conectando...")
                def worker():
                    ok, msg = self.controller.login_account(srv_var.get(), l_id.get(), l_pw.get())
                    win.after(0, lambda: (feedback.configure(text=msg), self._refresh_list(), self._refresh_account_label(), win.destroy() if ok else None))
                threading.Thread(target=worker, daemon=True).start()

            tk.Button(tab_login, text="Iniciar sesión y sincronizar", bg=t["accent"], fg=t["accent_text"], relief="flat", pady=7, command=do_login).pack(fill="x")
            nb.add(tab_login, text="Iniciar sesión")

            # Register tab
            tab_reg = tk.Frame(nb, bg=t["bg_canvas"], padx=8, pady=10)
            tk.Label(tab_reg, text="Usuario (3-32 caracteres)", bg=t["bg_canvas"], fg=t["text_secondary"]).pack(anchor="w")
            r_usr = tk.Entry(tab_reg, bg=t["bg_surface"], fg=t["text_primary"], relief="solid", bd=1)
            r_usr.pack(fill="x", pady=(2, 5))
            tk.Label(tab_reg, text="Correo electrónico", bg=t["bg_canvas"], fg=t["text_secondary"]).pack(anchor="w")
            r_eml = tk.Entry(tab_reg, bg=t["bg_surface"], fg=t["text_primary"], relief="solid", bd=1)
            r_eml.pack(fill="x", pady=(2, 5))
            tk.Label(tab_reg, text="Contraseña (mín. 8 caracteres)", bg=t["bg_canvas"], fg=t["text_secondary"]).pack(anchor="w")
            r_pw = tk.Entry(tab_reg, show="•", bg=t["bg_surface"], fg=t["text_primary"], relief="solid", bd=1)
            r_pw.pack(fill="x", pady=(2, 8))

            def do_register():
                feedback.configure(text="Creando cuenta...")
                def worker():
                    ok, msg = self.controller.register_account(srv_var.get(), r_usr.get(), r_eml.get(), r_pw.get())
                    win.after(0, lambda: (feedback.configure(text=msg), self._refresh_list(), self._refresh_account_label(), win.destroy() if ok else None))
                threading.Thread(target=worker, daemon=True).start()

            tk.Button(tab_reg, text="Crear cuenta y subir notas", bg=t["accent"], fg=t["accent_text"], relief="flat", pady=7, command=do_register).pack(fill="x")
            nb.add(tab_reg, text="Crear cuenta")

            tk.Button(pad, text="Exportar respaldo JSON", bg=t["bg_surface"], fg=t["text_primary"], relief="flat", bd=1, pady=5, command=lambda: self._export_backup(feedback)).pack(fill="x", pady=(8, 4))
            feedback.pack(anchor="w", pady=4)

    def _export_backup(self, feedback: tk.Label) -> None:
        path = filedialog.asksaveasfilename(
            title="Guardar respaldo JSON",
            defaultextension=".json",
            initialfile="notehurts-respaldo.json",
            filetypes=[("JSON", "*.json")],
        )
        if not path:
            return
        count = self.controller.export_backup(path)
        feedback.configure(text=f"Respaldo guardado ({count} notas).")

    def _on_close(self) -> None:
        if self._current_note:
            self._save_current(False)
        self.controller.close()
        self.root.destroy()

    def run(self) -> int:
        self.root.mainloop()
        return 0


def run_tk() -> int:
    return NoteHurtsTkApp().run()


if __name__ == "__main__":
    raise SystemExit(run_tk())
