"""Lienzo de dibujo cross-platform en Tkinter para Windows (.exe) y Linux fallback."""

from __future__ import annotations

import math
import tkinter as tk
from tkinter import colorchooser, filedialog, ttk
from typing import Callable, Optional

from client_core.theme import INK_SWATCHES, get_theme
from shared.history import HistoryStack
from shared.models import DrawingData, Stroke, TOOL_DEFINITIONS


def _blend_with_paper(hex_color: str, paper_hex: str, alpha: float) -> str:
    """Simula transparencia de marcador/lápiz sobre papel en Tkinter."""
    def parse(h: str) -> tuple[int, int, int]:
        c = h.lstrip("#")
        return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)

    try:
        r1, g1, b1 = parse(hex_color)
        r2, g2, b2 = parse(paper_hex)
    except Exception:
        return hex_color
    a = max(0.0, min(1.0, alpha))
    r = int(r1 * a + r2 * (1.0 - a))
    g = int(g1 * a + g2 * (1.0 - a))
    b = int(b1 * a + b2 * (1.0 - a))
    return f"#{r:02X}{g:02X}{b:02X}"


class TkDrawingPanel(tk.Frame):
    """Panel completo de dibujo con lápiz, bolígrafo, pincel, marcador, goma y color."""

    def __init__(
        self,
        master,
        theme_name: str,
        on_save: Callable[[DrawingData], None],
        on_close: Callable[[], None],
    ) -> None:
        self.theme = get_theme(theme_name)
        super().__init__(master, bg=self.theme["bg_sidebar"])
        self.on_save = on_save
        self.on_close = on_close

        self.drawing_data = DrawingData()
        self.history = HistoryStack(initial_state=[], max_depth=120)
        self.current_tool = "pen"
        self.current_color = "#1F1D1A"
        self.current_size = float(TOOL_DEFINITIONS["pen"]["default_size"])
        self.show_grid = True
        self._active_stroke: Optional[Stroke] = None
        self._last_xy: Optional[tuple[float, float]] = None
        self._tool_buttons: dict[str, tk.Button] = {}

        self._build_ui()

    def apply_theme(self, theme_name: str) -> None:
        self.theme = get_theme(theme_name)
        self.configure(bg=self.theme["bg_sidebar"])
        self._toolbar.configure(bg=self.theme["bg_sidebar"])
        self._color_bar.configure(bg=self.theme["bg_sidebar"])
        self._status_lbl.configure(bg=self.theme["bg_sidebar"], fg=self.theme["text_muted"])
        self._highlight_active_tool()

    def _build_ui(self) -> None:
        t = self.theme
        self._toolbar = tk.Frame(self, bg=t["bg_sidebar"], padx=10, pady=8)
        self._toolbar.pack(fill="x")

        for tool_id in ("pencil", "pen", "brush", "marker", "eraser"):
            spec = TOOL_DEFINITIONS[tool_id]
            btn = tk.Button(
                self._toolbar,
                text=spec["label"],
                relief="flat",
                bd=0,
                padx=10,
                pady=5,
                cursor="hand2",
                font=("Segoe UI", 9, "bold" if tool_id == "pen" else "normal"),
                command=lambda tid=tool_id: self.set_tool(tid),
            )
            btn.pack(side="left", padx=2)
            self._tool_buttons[tool_id] = btn

        tk.Label(self._toolbar, text="  Grosor:", bg=t["bg_sidebar"], fg=t["text_muted"]).pack(side="left")
        self._size_var = tk.DoubleVar(value=self.current_size)
        self._size_scale = ttk.Scale(
            self._toolbar,
            from_=1,
            to=64,
            variable=self._size_var,
            command=lambda val: setattr(self, "current_size", float(val)),
            length=100,
        )
        self._size_scale.pack(side="left", padx=6)

        # Acciones a la derecha
        for text, cmd, accent in (
            ("Volver al texto", self._save_and_close, False),
            ("Guardar dibujo", self._save_only, True),
            ("PNG", self._export_png, False),
            ("Limpiar", self.clear_all, False),
            ("Puntos", self._toggle_grid, False),
            ("Rehacer", self.redo, False),
            ("Deshacer", self.undo, False),
        ):
            btn = tk.Button(
                self._toolbar,
                text=text,
                relief="flat",
                bd=0,
                padx=9,
                pady=5,
                cursor="hand2",
                bg=t["accent"] if accent else t["bg_surface"],
                fg=t["accent_text"] if accent else t["text_primary"],
                font=("Segoe UI", 9, "bold" if accent else "normal"),
                command=cmd,
            )
            btn.pack(side="right", padx=2)

        # Fila de selector de color
        self._color_bar = tk.Frame(self, bg=t["bg_sidebar"], padx=10, pady=6)
        self._color_bar.pack(fill="x")
        tk.Label(self._color_bar, text="Tinta:", bg=t["bg_sidebar"], fg=t["text_muted"]).pack(side="left", padx=(0, 6))

        for hex_col, _label in INK_SWATCHES:
            sw = tk.Button(
                self._color_bar,
                bg=hex_col,
                activebackground=hex_col,
                width=2,
                height=1,
                relief="solid",
                bd=1,
                cursor="hand2",
                command=lambda c=hex_col: self.set_color(c),
            )
            sw.pack(side="left", padx=2)

        self._picker_btn = tk.Button(
            self._color_bar,
            text="Elegir color...",
            relief="flat",
            bd=0,
            padx=9,
            pady=3,
            bg=t["bg_surface"],
            fg=t["text_primary"],
            cursor="hand2",
            command=self._open_color_picker,
        )
        self._picker_btn.pack(side="left", padx=8)

        self._active_color_chip = tk.Label(self._color_bar, bg=self.current_color, width=3, relief="solid", bd=1)
        self._active_color_chip.pack(side="left", padx=2)

        self._status_lbl = tk.Label(self._color_bar, text="0 trazos", bg=t["bg_sidebar"], fg=t["text_muted"])
        self._status_lbl.pack(side="right")

        # Lienzo
        holder = tk.Frame(self, bg=t["border_strong"], padx=1, pady=1)
        holder.pack(fill="both", expand=True, padx=14, pady=(4, 14))

        self.canvas = tk.Canvas(
            holder,
            bg=self.drawing_data.background,
            highlightthickness=0,
            cursor="crosshair",
        )
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _e: self.redraw())
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)

        self._highlight_active_tool()

    def load_drawing(self, raw_drawing: dict | DrawingData) -> None:
        if isinstance(raw_drawing, DrawingData):
            self.drawing_data = DrawingData.from_dict(raw_drawing.to_dict())
        else:
            self.drawing_data = DrawingData.from_dict(raw_drawing)
        self.history.reset([s.to_dict() for s in self.drawing_data.strokes])
        self._active_stroke = None
        self.redraw()
        self._update_status()

    def set_tool(self, tool_id: str) -> None:
        if tool_id in TOOL_DEFINITIONS:
            self.current_tool = tool_id
            self.current_size = float(TOOL_DEFINITIONS[tool_id]["default_size"])
            self._size_var.set(self.current_size)
            self._highlight_active_tool()
            self.canvas.configure(cursor="circle" if tool_id == "eraser" else "crosshair")

    def set_color(self, hex_col: str) -> None:
        self.current_color = hex_col.upper()
        self._active_color_chip.configure(bg=self.current_color)
        if self.current_tool == "eraser":
            self.set_tool("pen")

    def _open_color_picker(self) -> None:
        result = colorchooser.askcolor(color=self.current_color, title="Seleccionar color de tinta")
        if result and result[1]:
            self.set_color(result[1])

    def _highlight_active_tool(self) -> None:
        t = self.theme
        for tid, btn in self._tool_buttons.items():
            active = tid == self.current_tool
            btn.configure(
                bg=t["accent"] if active else t["bg_surface"],
                fg=t["accent_text"] if active else t["text_primary"],
                font=("Segoe UI", 9, "bold" if active else "normal"),
            )

    def _toggle_grid(self) -> None:
        self.show_grid = not self.show_grid
        self.redraw()

    def undo(self) -> None:
        prev = self.history.undo()
        if prev is None:
            return
        self.drawing_data.strokes = [Stroke.from_dict(s) for s in prev]
        self.redraw()
        self._update_status()

    def redo(self) -> None:
        nxt = self.history.redo()
        if nxt is None:
            return
        self.drawing_data.strokes = [Stroke.from_dict(s) for s in nxt]
        self.redraw()
        self._update_status()

    def clear_all(self) -> None:
        if not self.drawing_data.strokes:
            return
        self.drawing_data.strokes = []
        self.history.push([])
        self.redraw()
        self._update_status()

    def _save_only(self) -> None:
        self.on_save(self.drawing_data)
        self._status_lbl.configure(text="Dibujo guardado ✓")

    def _save_and_close(self) -> None:
        self.on_save(self.drawing_data)
        self.on_close()

    def _export_png(self) -> None:
        path = filedialog.asksaveasfilename(
            title="Exportar dibujo",
            defaultextension=".png",
            filetypes=[("Imagen PNG", "*.png"), ("PostScript", "*.ps")],
        )
        if not path:
            return
        if path.lower().endswith(".ps"):
            self.canvas.postscript(file=path, colormode="color")
            self._status_lbl.configure(text="Exportado a PS ✓")
            return
        try:
            from PIL import Image, ImageDraw  # type: ignore

            w, h = int(self.drawing_data.width), int(self.drawing_data.height)
            img = Image.new("RGBA", (w, h), self.drawing_data.background)
            draw = ImageDraw.Draw(img, "RGBA")
            for stroke in self.drawing_data.strokes:
                pts = [(p[0], p[1]) for p in stroke.points]
                if len(pts) < 2:
                    continue
                if stroke.tool == "eraser":
                    col = self.drawing_data.background
                    draw.line(pts, fill=col, width=max(1, int(stroke.size)), joint="curve")
                else:
                    c = stroke.color.lstrip("#")
                    rgb = (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16))
                    alpha = int(255 * (0.32 if stroke.tool == "marker" else stroke.opacity))
                    draw.line(pts, fill=(*rgb, alpha), width=max(1, int(stroke.size)), joint="curve")
            img.save(path, "PNG")
            self._status_lbl.configure(text="Exportado a PNG ✓")
        except ImportError:
            ps_path = path.rsplit(".", 1)[0] + ".ps"
            self.canvas.postscript(file=ps_path, colormode="color")
            self._status_lbl.configure(text="Exportado a PS (instala Pillow para PNG)")

    def _widget_to_logical(self, wx: float, wy: float) -> tuple[float, float]:
        cw = max(1.0, float(self.canvas.winfo_width()))
        ch = max(1.0, float(self.canvas.winfo_height()))
        return (wx / cw) * self.drawing_data.width, (wy / ch) * self.drawing_data.height

    def _logical_to_widget(self, lx: float, ly: float) -> tuple[float, float]:
        cw = max(1.0, float(self.canvas.winfo_width()))
        ch = max(1.0, float(self.canvas.winfo_height()))
        return (lx / self.drawing_data.width) * cw, (ly / self.drawing_data.height) * ch

    def _on_press(self, event) -> None:
        lx, ly = self._widget_to_logical(event.x, event.y)
        spec = TOOL_DEFINITIONS[self.current_tool]
        self._active_stroke = Stroke(
            tool=self.current_tool,
            color=self.current_color,
            size=self.current_size,
            opacity=spec["opacity"],
            points=[[lx, ly, 1.0]],
        )
        self._last_xy = (event.x, event.y)
        self._render_stroke_segment(self._active_stroke, event.x, event.y, event.x + 0.5, event.y + 0.5)

    def _on_drag(self, event) -> None:
        if not self._active_stroke or not self._last_xy:
            return
        if math.hypot(event.x - self._last_xy[0], event.y - self._last_xy[1]) < 2.2:
            return
        lx, ly = self._widget_to_logical(event.x, event.y)
        self._active_stroke.points.append([lx, ly, 1.0])
        self._render_stroke_segment(self._active_stroke, self._last_xy[0], self._last_xy[1], event.x, event.y)
        self._last_xy = (event.x, event.y)

    def _on_release(self, _event) -> None:
        if not self._active_stroke:
            return
        self.drawing_data.strokes.append(self._active_stroke)
        self._active_stroke = None
        self._last_xy = None
        self.history.push([s.to_dict() for s in self.drawing_data.strokes])
        self._update_status()

    def _render_stroke_segment(self, stroke: Stroke, x1: float, y1: float, x2: float, y2: float) -> None:
        cw = max(1.0, float(self.canvas.winfo_width()))
        scale = cw / max(1.0, self.drawing_data.width)
        width = max(1.0, stroke.size * scale)
        bg = self.drawing_data.background

        if stroke.tool == "eraser":
            self.canvas.create_line(x1, y1, x2, y2, fill=bg, width=width, capstyle=tk.ROUND)
        elif stroke.tool == "marker":
            col = _blend_with_paper(stroke.color, bg, 0.34)
            self.canvas.create_line(x1, y1, x2, y2, fill=col, width=width, capstyle=tk.PROJECTING)
        elif stroke.tool == "brush":
            halo = _blend_with_paper(stroke.color, bg, 0.30)
            core = _blend_with_paper(stroke.color, bg, 0.90)
            self.canvas.create_line(x1, y1, x2, y2, fill=halo, width=width * 1.32, capstyle=tk.ROUND)
            self.canvas.create_line(x1, y1, x2, y2, fill=core, width=width * 0.85, capstyle=tk.ROUND)
        elif stroke.tool == "pencil":
            col = _blend_with_paper(stroke.color, bg, 0.68)
            self.canvas.create_line(x1, y1, x2, y2, fill=col, width=max(1.0, width * 0.9), capstyle=tk.ROUND)
        else:
            self.canvas.create_line(x1, y1, x2, y2, fill=stroke.color, width=width, capstyle=tk.ROUND)

    def _render_full_stroke(self, stroke: Stroke) -> None:
        pts = stroke.points
        if not pts:
            return
        if len(pts) == 1:
            x, y = self._logical_to_widget(pts[0][0], pts[0][1])
            self._render_stroke_segment(stroke, x, y, x + 0.5, y + 0.5)
            return
        coords: list[float] = []
        for p in pts:
            wx, wy = self._logical_to_widget(p[0], p[1])
            coords.extend([wx, wy])
        cw = max(1.0, float(self.canvas.winfo_width()))
        scale = cw / max(1.0, self.drawing_data.width)
        width = max(1.0, stroke.size * scale)
        bg = self.drawing_data.background

        if stroke.tool == "eraser":
            self.canvas.create_line(*coords, fill=bg, width=width, capstyle=tk.ROUND, joinstyle=tk.ROUND, smooth=True)
        elif stroke.tool == "marker":
            col = _blend_with_paper(stroke.color, bg, 0.34)
            self.canvas.create_line(*coords, fill=col, width=width, capstyle=tk.PROJECTING, joinstyle=tk.BEVEL)
        elif stroke.tool == "brush":
            halo = _blend_with_paper(stroke.color, bg, 0.30)
            core = _blend_with_paper(stroke.color, bg, 0.90)
            self.canvas.create_line(*coords, fill=halo, width=width * 1.32, capstyle=tk.ROUND, joinstyle=tk.ROUND, smooth=True)
            self.canvas.create_line(*coords, fill=core, width=width * 0.85, capstyle=tk.ROUND, joinstyle=tk.ROUND, smooth=True)
        elif stroke.tool == "pencil":
            col = _blend_with_paper(stroke.color, bg, 0.68)
            self.canvas.create_line(*coords, fill=col, width=max(1.0, width * 0.9), capstyle=tk.ROUND, joinstyle=tk.ROUND, smooth=True)
        else:
            self.canvas.create_line(*coords, fill=stroke.color, width=width, capstyle=tk.ROUND, joinstyle=tk.ROUND, smooth=True)

    def redraw(self) -> None:
        self.canvas.delete("all")
        self.canvas.configure(bg=self.drawing_data.background)
        cw = self.canvas.winfo_width()
        ch = self.canvas.winfo_height()
        if self.show_grid and cw > 40 and ch > 40:
            step = 28
            for gx in range(step, cw, step):
                for gy in range(step, ch, step):
                    self.canvas.create_oval(gx - 1, gy - 1, gx + 1, gy + 1, fill="#DFD8CB", outline="")
        for stroke in self.drawing_data.strokes:
            self._render_full_stroke(stroke)

    def _update_status(self) -> None:
        c = len(self.drawing_data.strokes)
        self._status_lbl.configure(text=f"{c} trazo{'s' if c != 1 else ''}")
