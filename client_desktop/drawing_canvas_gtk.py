"""Lienzo de dibujo vector/Cairo de alta calidad para GTK4 (NoteHurts)."""

from __future__ import annotations

import copy
import math
from typing import Callable, Optional

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gtk

from client_core.theme import INK_SWATCHES, hex_to_rgba_float
from shared.history import HistoryStack
from shared.models import (
    DEFAULT_CANVAS_HEIGHT,
    DEFAULT_CANVAS_WIDTH,
    DrawingData,
    Stroke,
    TOOL_DEFINITIONS,
)


def _draw_stroke_on_ctx(ctx: cairo.Context, stroke: Stroke, scale_x: float, scale_y: float) -> None:
    pts = stroke.points
    if not pts:
        return
    avg_scale = (scale_x + scale_y) / 2.0
    width = max(1.0, stroke.size * avg_scale)
    ctx.save()

    if stroke.tool == "eraser":
        ctx.set_operator(cairo.OPERATOR_CLEAR)
        ctx.set_source_rgba(0, 0, 0, 1.0)
        ctx.set_line_cap(cairo.LINE_CAP_ROUND)
        ctx.set_line_join(cairo.LINE_JOIN_ROUND)
        ctx.set_line_width(width)
        _trace_smooth_path(ctx, pts, scale_x, scale_y)
        ctx.stroke()
        ctx.restore()
        return

    r, g, b, a = hex_to_rgba_float(stroke.color, stroke.opacity)
    ctx.set_operator(cairo.OPERATOR_OVER)

    if stroke.tool == "marker":
        # Resaltador translúcido de punta plana
        ctx.set_source_rgba(r, g, b, min(0.38, a))
        ctx.set_line_cap(cairo.LINE_CAP_SQUARE)
        ctx.set_line_join(cairo.LINE_JOIN_BEVEL)
        ctx.set_line_width(width)
        _trace_smooth_path(ctx, pts, scale_x, scale_y)
        ctx.stroke()
    elif stroke.tool == "brush":
        # Pincel expresivo: halo suave + núcleo pigmentado
        ctx.set_line_cap(cairo.LINE_CAP_ROUND)
        ctx.set_line_join(cairo.LINE_JOIN_ROUND)
        ctx.set_source_rgba(r, g, b, a * 0.28)
        ctx.set_line_width(width * 1.38)
        _trace_smooth_path(ctx, pts, scale_x, scale_y)
        ctx.stroke()

        ctx.set_source_rgba(r, g, b, min(0.95, a))
        ctx.set_line_width(width * 0.88)
        _trace_smooth_path(ctx, pts, scale_x, scale_y)
        ctx.stroke()
    elif stroke.tool == "pencil":
        # Lápiz de grafito: trazo fino con textura sutil de doble pasada ligera
        ctx.set_line_cap(cairo.LINE_CAP_ROUND)
        ctx.set_line_join(cairo.LINE_JOIN_ROUND)
        ctx.set_source_rgba(r, g, b, a * 0.55)
        ctx.set_line_width(width * 1.15)
        _trace_smooth_path(ctx, pts, scale_x, scale_y)
        ctx.stroke()

        ctx.set_source_rgba(r, g, b, a * 0.82)
        ctx.set_line_width(max(0.8, width * 0.72))
        ctx.set_dash([width * 2.4, width * 0.45])
        _trace_smooth_path(ctx, pts, scale_x, scale_y)
        ctx.stroke()
    else:
        # Bolígrafo: línea de tinta nítida y continua
        ctx.set_source_rgba(r, g, b, 1.0)
        ctx.set_line_cap(cairo.LINE_CAP_ROUND)
        ctx.set_line_join(cairo.LINE_JOIN_ROUND)
        ctx.set_line_width(width)
        _trace_smooth_path(ctx, pts, scale_x, scale_y)
        ctx.stroke()

    ctx.restore()


def _trace_smooth_path(ctx: cairo.Context, pts: list, sx: float, sy: float) -> None:
    if len(pts) == 1:
        x, y = pts[0][0] * sx, pts[0][1] * sy
        ctx.move_to(x, y)
        ctx.line_to(x + 0.1, y + 0.1)
        return
    ctx.move_to(pts[0][0] * sx, pts[0][1] * sy)
    for i in range(1, len(pts) - 1):
        x1, y1 = pts[i][0] * sx, pts[i][1] * sy
        x2, y2 = pts[i + 1][0] * sx, pts[i + 1][1] * sy
        mx, my = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        ctx.curve_to(x1, y1, x1, y1, mx, my)
    ctx.line_to(pts[-1][0] * sx, pts[-1][1] * sy)


class GtkDrawingCanvas(Gtk.DrawingArea):
    """Lienzo interactivo con herramientas, undo/redo y exportación PNG."""

    def __init__(self, on_change: Optional[Callable[[], None]] = None) -> None:
        super().__init__()
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.set_content_width(640)
        self.set_content_height(420)
        self.set_draw_func(self._on_draw)

        self.on_change = on_change
        self.drawing_data = DrawingData()
        self.history = HistoryStack(initial_state=[], max_depth=120)
        self.current_tool = "pen"
        self.current_color = "#1F1D1A"
        self.current_size = TOOL_DEFINITIONS["pen"]["default_size"]
        self.show_grid = True

        self._active_stroke: Optional[Stroke] = None
        self._last_point: Optional[tuple[float, float]] = None
        self._hover_pos: Optional[tuple[float, float]] = None

        # Gesto de arrastre (ratón, lápiz óptico o táctil)
        drag = Gtk.GestureDrag.new()
        drag.connect("drag-begin", self._on_drag_begin)
        drag.connect("drag-update", self._on_drag_update)
        drag.connect("drag-end", self._on_drag_end)
        self.add_controller(drag)

        # Seguimiento de cursor para vista previa de goma/pincel
        motion = Gtk.EventControllerMotion.new()
        motion.connect("motion", self._on_motion)
        motion.connect("leave", self._on_leave)
        self.add_controller(motion)

    def load_drawing(self, raw_drawing: dict | DrawingData) -> None:
        if isinstance(raw_drawing, DrawingData):
            self.drawing_data = DrawingData.from_dict(raw_drawing.to_dict())
        else:
            self.drawing_data = DrawingData.from_dict(raw_drawing)
        self.history.reset([s.to_dict() for s in self.drawing_data.strokes])
        self._active_stroke = None
        self.queue_draw()

    def get_drawing_data(self) -> DrawingData:
        return self.drawing_data

    def set_tool(self, tool_id: str) -> None:
        if tool_id in TOOL_DEFINITIONS:
            self.current_tool = tool_id
            self.current_size = TOOL_DEFINITIONS[tool_id]["default_size"]
            self.queue_draw()

    def set_color(self, hex_color: str) -> None:
        if hex_color and hex_color.startswith("#") and len(hex_color) == 7:
            self.current_color = hex_color.upper()

    def set_size(self, size: float) -> None:
        self.current_size = max(1.0, min(80.0, float(size)))
        self.queue_draw()

    def toggle_grid(self) -> None:
        self.show_grid = not self.show_grid
        self.queue_draw()

    def undo(self) -> bool:
        prev = self.history.undo()
        if prev is None:
            return False
        self.drawing_data.strokes = [Stroke.from_dict(s) for s in prev]
        self.queue_draw()
        if self.on_change:
            self.on_change()
        return True

    def redo(self) -> bool:
        nxt = self.history.redo()
        if nxt is None:
            return False
        self.drawing_data.strokes = [Stroke.from_dict(s) for s in nxt]
        self.queue_draw()
        if self.on_change:
            self.on_change()
        return True

    def clear_all(self) -> None:
        if not self.drawing_data.strokes:
            return
        self.drawing_data.strokes = []
        self.history.push([])
        self.queue_draw()
        if self.on_change:
            self.on_change()

    def export_png(self, path: str) -> None:
        w = int(DEFAULT_CANVAS_WIDTH)
        h = int(DEFAULT_CANVAS_HEIGHT)
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
        ctx = cairo.Context(surface)
        r, g, b, _ = hex_to_rgba_float(self.drawing_data.background, 1.0)
        ctx.set_source_rgb(r, g, b)
        ctx.paint()

        ink_surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
        ink_ctx = cairo.Context(ink_surface)
        sx = w / max(1.0, self.drawing_data.width)
        sy = h / max(1.0, self.drawing_data.height)
        for stroke in self.drawing_data.strokes:
            _draw_stroke_on_ctx(ink_ctx, stroke, sx, sy)
        ctx.set_source_surface(ink_surface, 0, 0)
        ctx.paint()
        surface.write_to_png(path)

    def _widget_to_logical(self, wx: float, wy: float) -> tuple[float, float]:
        w = max(1.0, float(self.get_width()))
        h = max(1.0, float(self.get_height()))
        lx = (wx / w) * self.drawing_data.width
        ly = (wy / h) * self.drawing_data.height
        return lx, ly

    def _on_drag_begin(self, gesture, x: float, y: float) -> None:
        lx, ly = self._widget_to_logical(x, y)
        spec = TOOL_DEFINITIONS[self.current_tool]
        self._active_stroke = Stroke(
            tool=self.current_tool,
            color=self.current_color,
            size=self.current_size,
            opacity=spec["opacity"],
            points=[[lx, ly, 1.0]],
        )
        self._last_point = (x, y)
        self._hover_pos = (x, y)
        self.queue_draw()

    def _on_drag_update(self, gesture, offset_x: float, offset_y: float) -> None:
        if not self._active_stroke:
            return
        ok, start_x, start_y = gesture.get_start_point()
        if not ok:
            return
        wx, wy = start_x + offset_x, start_y + offset_y
        self._hover_pos = (wx, wy)
        if self._last_point:
            dist = math.hypot(wx - self._last_point[0], wy - self._last_point[1])
            if dist < 2.2:
                return
        self._last_point = (wx, wy)
        lx, ly = self._widget_to_logical(wx, wy)
        self._active_stroke.points.append([lx, ly, 1.0])
        self.queue_draw()

    def _on_drag_end(self, gesture, offset_x: float, offset_y: float) -> None:
        if not self._active_stroke:
            return
        self.drawing_data.strokes.append(self._active_stroke)
        self._active_stroke = None
        self._last_point = None
        self.history.push([s.to_dict() for s in self.drawing_data.strokes])
        self.queue_draw()
        if self.on_change:
            self.on_change()

    def _on_motion(self, ctrl, x: float, y: float) -> None:
        self._hover_pos = (x, y)
        if self.current_tool == "eraser":
            self.queue_draw()

    def _on_leave(self, ctrl) -> None:
        self._hover_pos = None
        self.queue_draw()

    def _on_draw(self, area, ctx: cairo.Context, width: int, height: int) -> None:
        if width <= 0 or height <= 0:
            return
        # Papel cálido de fondo
        r, g, b, _ = hex_to_rgba_float(self.drawing_data.background, 1.0)
        ctx.set_source_rgb(r, g, b)
        ctx.paint()

        # Cuadrícula punteada editorial muy sutil
        if self.show_grid:
            ctx.save()
            ctx.set_source_rgba(0.55, 0.50, 0.43, 0.20)
            step = 28
            for gx in range(step, width, step):
                for gy in range(step, height, step):
                    ctx.arc(gx, gy, 1.05, 0, math.tau)
                    ctx.fill()
            ctx.restore()

        # Capa de tinta independiente para que la goma use OPERATOR_CLEAR sin borrar el papel
        ink_surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
        ink_ctx = cairo.Context(ink_surface)
        sx = width / max(1.0, self.drawing_data.width)
        sy = height / max(1.0, self.drawing_data.height)

        for stroke in self.drawing_data.strokes:
            _draw_stroke_on_ctx(ink_ctx, stroke, sx, sy)
        if self._active_stroke:
            _draw_stroke_on_ctx(ink_ctx, self._active_stroke, sx, sy)

        ctx.set_source_surface(ink_surface, 0, 0)
        ctx.paint()

        # Borde sutil de hoja
        ctx.save()
        ctx.set_source_rgba(0.50, 0.45, 0.39, 0.22)
        ctx.set_line_width(1.0)
        ctx.rectangle(0.5, 0.5, width - 1, height - 1)
        ctx.stroke()
        ctx.restore()

        # Aro guía para la goma
        if self.current_tool == "eraser" and self._hover_pos:
            hx, hy = self._hover_pos
            radius = max(4.0, (self.current_size * (sx + sy) / 2.0) / 2.0)
            ctx.save()
            ctx.set_source_rgba(0.18, 0.16, 0.14, 0.55)
            ctx.set_line_width(1.2)
            ctx.arc(hx, hy, radius, 0, math.tau)
            ctx.stroke()
            ctx.restore()


class GtkDrawingPanel(Gtk.Box):
    """Panel completo de dibujo que se abre dentro de una nota específica."""

    def __init__(
        self,
        on_save: Callable[[DrawingData], None],
        on_close: Callable[[], None],
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add_css_class("drawing-panel")
        self.on_save = on_save
        self.on_close = on_close
        self._tool_buttons: dict[str, Gtk.ToggleButton] = {}
        self._swatch_buttons: list[Gtk.Button] = []

        # Barra superior de herramientas
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        bar.add_css_class("drawing-toolbar")
        bar.set_margin_start(12)
        bar.set_margin_end(12)
        bar.set_margin_top(8)
        bar.set_margin_bottom(8)

        # Herramientas: Lápiz, Bolígrafo, Pincel, Marcador, Goma
        tool_group = None
        for tool_id in ("pencil", "pen", "brush", "marker", "eraser"):
            spec = TOOL_DEFINITIONS[tool_id]
            btn = Gtk.ToggleButton(label=spec["label"])
            btn.set_tooltip_text(spec["description"])
            btn.add_css_class("tool-chip")
            if tool_group is None:
                tool_group = btn
            else:
                btn.set_group(tool_group)
            btn.connect("toggled", self._on_tool_toggled, tool_id)
            if tool_id == "pen":
                btn.set_active(True)
            self._tool_buttons[tool_id] = btn
            bar.append(btn)

        bar.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))

        # Grosor
        size_lbl = Gtk.Label(label="Grosor")
        size_lbl.add_css_class("muted-label")
        bar.append(size_lbl)
        self.size_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 1, 64, 1)
        self.size_scale.set_value(TOOL_DEFINITIONS["pen"]["default_size"])
        self.size_scale.set_size_request(110, -1)
        self.size_scale.set_draw_value(False)
        self.size_scale.connect("value-changed", self._on_size_changed)
        bar.append(self.size_scale)

        bar.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))

        # Acciones
        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        bar.append(spacer)

        self.btn_undo = Gtk.Button(label="Deshacer")
        self.btn_undo.add_css_class("flat-action")
        self.btn_undo.connect("clicked", lambda *_: self._do_undo())
        bar.append(self.btn_undo)

        self.btn_redo = Gtk.Button(label="Rehacer")
        self.btn_redo.add_css_class("flat-action")
        self.btn_redo.connect("clicked", lambda *_: self._do_redo())
        bar.append(self.btn_redo)

        btn_grid = Gtk.Button(label="Puntos")
        btn_grid.set_tooltip_text("Mostrar u ocultar guía punteada")
        btn_grid.add_css_class("flat-action")
        btn_grid.connect("clicked", lambda *_: self.canvas.toggle_grid())
        bar.append(btn_grid)

        btn_clear = Gtk.Button(label="Limpiar")
        btn_clear.add_css_class("flat-action")
        btn_clear.connect("clicked", lambda *_: self.canvas.clear_all())
        bar.append(btn_clear)

        btn_export = Gtk.Button(label="PNG")
        btn_export.set_tooltip_text("Exportar dibujo como imagen PNG")
        btn_export.add_css_class("flat-action")
        btn_export.connect("clicked", self._on_export_png)
        bar.append(btn_export)

        btn_save = Gtk.Button(label="Guardar dibujo")
        btn_save.add_css_class("accent-btn")
        btn_save.connect("clicked", lambda *_: self._save_and_notify())
        bar.append(btn_save)

        btn_close = Gtk.Button(label="Volver al texto")
        btn_close.add_css_class("flat-action")
        btn_close.connect("clicked", lambda *_: self._close_panel())
        bar.append(btn_close)

        self.append(bar)

        # Segunda fila: Selector de colores curado + selector libre
        color_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        color_bar.add_css_class("color-bar")
        color_bar.set_margin_start(12)
        color_bar.set_margin_end(12)
        color_bar.set_margin_bottom(8)

        clbl = Gtk.Label(label="Tinta:")
        clbl.add_css_class("muted-label")
        color_bar.append(clbl)

        for hex_col, label in INK_SWATCHES:
            sw = Gtk.Button()
            sw.set_size_request(24, 24)
            sw.set_tooltip_text(f"{label} ({hex_col})")
            sw.add_css_class("color-swatch")
            provider = Gtk.CssProvider()
            provider.load_from_string(
                f"button {{ background: {hex_col}; min-width: 24px; min-height: 24px; "
                f"padding: 0; border-radius: 12px; border: 2px solid rgba(31,29,26,0.18); }}"
            )
            sw.get_style_context().add_provider(provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            sw.connect("clicked", lambda _, c=hex_col: self._select_color(c))
            self._swatch_buttons.append(sw)
            color_bar.append(sw)

        self.color_btn = Gtk.ColorDialogButton.new(Gtk.ColorDialog.new())
        self.color_btn.set_tooltip_text("Elegir cualquier color personalizado")
        rgba = Gdk.RGBA()
        rgba.parse("#1F1D1A")
        self.color_btn.set_rgba(rgba)
        self.color_btn.connect("notify::rgba", self._on_custom_color)
        color_bar.append(self.color_btn)

        self.stroke_status = Gtk.Label(label="0 trazos")
        self.stroke_status.add_css_class("muted-label")
        self.stroke_status.set_hexpand(True)
        self.stroke_status.set_halign(Gtk.Align.END)
        color_bar.append(self.stroke_status)

        self.append(color_bar)

        # Contenedor con margen tipo mesa de dibujo
        canvas_frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        canvas_frame.set_margin_start(14)
        canvas_frame.set_margin_end(14)
        canvas_frame.set_margin_bottom(14)
        canvas_frame.set_vexpand(True)
        canvas_frame.add_css_class("canvas-frame")

        self.canvas = GtkDrawingCanvas(on_change=self._refresh_status)
        canvas_frame.append(self.canvas)
        self.append(canvas_frame)

    def load_drawing(self, raw_drawing: dict) -> None:
        self.canvas.load_drawing(raw_drawing)
        self._refresh_status()

    def _refresh_status(self) -> None:
        count = len(self.canvas.drawing_data.strokes)
        self.stroke_status.set_text(f"{count} trazo{'s' if count != 1 else ''}")
        self.btn_undo.set_sensitive(self.canvas.history.can_undo)
        self.btn_redo.set_sensitive(self.canvas.history.can_redo)

    def _on_tool_toggled(self, btn: Gtk.ToggleButton, tool_id: str) -> None:
        if btn.get_active():
            self.canvas.set_tool(tool_id)
            spec = TOOL_DEFINITIONS[tool_id]
            self.size_scale.set_value(spec["default_size"])

    def _on_size_changed(self, scale: Gtk.Scale) -> None:
        self.canvas.set_size(scale.get_value())

    def _select_color(self, hex_col: str) -> None:
        self.canvas.set_color(hex_col)
        rgba = Gdk.RGBA()
        if rgba.parse(hex_col):
            self.color_btn.set_rgba(rgba)
        if self.canvas.current_tool == "eraser":
            self._tool_buttons["pen"].set_active(True)

    def _on_custom_color(self, btn: Gtk.ColorDialogButton, _param) -> None:
        rgba = btn.get_rgba()
        hex_col = f"#{int(rgba.red * 255):02X}{int(rgba.green * 255):02X}{int(rgba.blue * 255):02X}"
        self.canvas.set_color(hex_col)
        if self.canvas.current_tool == "eraser":
            self._tool_buttons["pen"].set_active(True)

    def _do_undo(self) -> None:
        self.canvas.undo()
        self._refresh_status()

    def _do_redo(self) -> None:
        self.canvas.redo()
        self._refresh_status()

    def _save_and_notify(self) -> None:
        self.on_save(self.canvas.get_drawing_data())
        self.stroke_status.set_text("Dibujo guardado ✓")

    def _close_panel(self) -> None:
        self.on_save(self.canvas.get_drawing_data())
        self.on_close()

    def _on_export_png(self, _btn) -> None:
        dialog = Gtk.FileDialog.new()
        dialog.set_title("Exportar dibujo como PNG")
        dialog.set_initial_name("boceto-notehurts.png")
        parent = self.get_root()

        def finish(dlg, res):
            try:
                gfile = dlg.save_finish(res)
                if gfile and gfile.get_path():
                    self.canvas.export_png(gfile.get_path())
                    self.stroke_status.set_text("Exportado a PNG ✓")
            except Exception:
                pass

        dialog.save(parent if isinstance(parent, Gtk.Window) else None, None, finish)
