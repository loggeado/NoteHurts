"""Lienzo táctil de dibujo en Kivy para Android (NoteHurts)."""

from __future__ import annotations

import math
from typing import Callable, Optional

from kivy.graphics import Color, Ellipse, Line, Rectangle
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.colorpicker import ColorPicker
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.slider import Slider
from kivy.uix.widget import Widget

from client_core.theme import INK_SWATCHES, get_theme, hex_to_rgba_float
from shared.history import HistoryStack
from shared.models import DrawingData, Stroke, TOOL_DEFINITIONS


class KivyDrawingCanvas(Widget):
    """Widget táctil que renderiza trazos vectoriales compatibles con escritorio."""

    def __init__(self, on_change: Optional[Callable[[], None]] = None, **kwargs) -> None:
        super().__init__(**kwargs)
        self.on_change = on_change
        self.drawing_data = DrawingData()
        self.history = HistoryStack(initial_state=[], max_depth=100)
        self.current_tool = "pen"
        self.current_color = "#1F1D1A"
        self.current_size = float(TOOL_DEFINITIONS["pen"]["default_size"])
        self.show_grid = True
        self._active_stroke: Optional[Stroke] = None
        self._last_xy: Optional[tuple[float, float]] = None

        self.bind(pos=lambda *_: self.redraw(), size=lambda *_: self.redraw())

    def load_drawing(self, raw_drawing: dict | DrawingData) -> None:
        if isinstance(raw_drawing, DrawingData):
            self.drawing_data = DrawingData.from_dict(raw_drawing.to_dict())
        else:
            self.drawing_data = DrawingData.from_dict(raw_drawing)
        self.history.reset([s.to_dict() for s in self.drawing_data.strokes])
        self._active_stroke = None
        self.redraw()

    def set_tool(self, tool_id: str) -> None:
        if tool_id in TOOL_DEFINITIONS:
            self.current_tool = tool_id
            self.current_size = float(TOOL_DEFINITIONS[tool_id]["default_size"])

    def set_color(self, hex_col: str) -> None:
        if hex_col and hex_col.startswith("#") and len(hex_col) == 7:
            self.current_color = hex_col.upper()

    def undo(self) -> None:
        prev = self.history.undo()
        if prev is None:
            return
        self.drawing_data.strokes = [Stroke.from_dict(s) for s in prev]
        self.redraw()
        if self.on_change:
            self.on_change()

    def redo(self) -> None:
        nxt = self.history.redo()
        if nxt is None:
            return
        self.drawing_data.strokes = [Stroke.from_dict(s) for s in nxt]
        self.redraw()
        if self.on_change:
            self.on_change()

    def clear_all(self) -> None:
        if not self.drawing_data.strokes:
            return
        self.drawing_data.strokes = []
        self.history.push([])
        self.redraw()
        if self.on_change:
            self.on_change()

    def _to_logical(self, x: float, y: float) -> tuple[float, float]:
        w = max(1.0, self.width)
        h = max(1.0, self.height)
        lx = ((x - self.x) / w) * self.drawing_data.width
        # Invertir Y para que las coordenadas coincidan con GTK4 / Tkinter (origen arriba-izquierda)
        ly = (1.0 - ((y - self.y) / h)) * self.drawing_data.height
        return lx, ly

    def _to_widget(self, lx: float, ly: float) -> tuple[float, float]:
        wx = self.x + (lx / max(1.0, self.drawing_data.width)) * self.width
        wy = self.y + (1.0 - (ly / max(1.0, self.drawing_data.height))) * self.height
        return wx, wy

    def _render_stroke(self, stroke: Stroke) -> None:
        pts = stroke.points
        if not pts:
            return
        flat: list[float] = []
        for p in pts:
            wx, wy = self._to_widget(p[0], p[1])
            flat.extend([wx, wy])
        scale = max(0.3, self.width / max(1.0, self.drawing_data.width))
        w = max(1.0, stroke.size * scale)

        if stroke.tool == "eraser":
            r, g, b, _ = hex_to_rgba_float(self.drawing_data.background, 1.0)
            Color(r, g, b, 1.0)
            Line(points=flat, width=w / 2.0, cap="round", joint="round")
        elif stroke.tool == "marker":
            r, g, b, a = hex_to_rgba_float(stroke.color, 0.30)
            Color(r, g, b, a)
            Line(points=flat, width=w / 2.0, cap="square", joint="bevel")
        elif stroke.tool == "brush":
            r, g, b, a = hex_to_rgba_float(stroke.color, stroke.opacity)
            Color(r, g, b, a * 0.28)
            Line(points=flat, width=(w * 1.35) / 2.0, cap="round", joint="round")
            Color(r, g, b, min(0.95, a))
            Line(points=flat, width=(w * 0.85) / 2.0, cap="round", joint="round")
        elif stroke.tool == "pencil":
            r, g, b, a = hex_to_rgba_float(stroke.color, 0.68)
            Color(r, g, b, a)
            Line(points=flat, width=max(0.8, w * 0.45), cap="round", joint="round")
        else:
            r, g, b, _ = hex_to_rgba_float(stroke.color, 1.0)
            Color(r, g, b, 1.0)
            Line(points=flat, width=w / 2.0, cap="round", joint="round")

    def redraw(self) -> None:
        self.canvas.clear()
        with self.canvas:
            r, g, b, _ = hex_to_rgba_float(self.drawing_data.background, 1.0)
            Color(r, g, b, 1.0)
            Rectangle(pos=self.pos, size=self.size)

            if self.show_grid:
                Color(0.55, 0.50, 0.43, 0.18)
                step = 36
                x = self.x + step
                while x < self.right:
                    y = self.y + step
                    while y < self.top:
                        Ellipse(pos=(x - 1.5, y - 1.5), size=(3, 3))
                        y += step
                    x += step

            for stroke in self.drawing_data.strokes:
                self._render_stroke(stroke)
            if self._active_stroke:
                self._render_stroke(self._active_stroke)

    def on_touch_down(self, touch):
        if not self.collide_point(*touch.pos):
            return super().on_touch_down(touch)
        touch.grab(self)
        lx, ly = self._to_logical(touch.x, touch.y)
        spec = TOOL_DEFINITIONS[self.current_tool]
        self._active_stroke = Stroke(
            tool=self.current_tool,
            color=self.current_color,
            size=self.current_size,
            opacity=spec["opacity"],
            points=[[lx, ly, 1.0]],
        )
        self._last_xy = (touch.x, touch.y)
        self.redraw()
        return True

    def on_touch_move(self, touch):
        if touch.grab_current is not self or not self._active_stroke:
            return super().on_touch_move(touch)
        if self._last_xy and math.hypot(touch.x - self._last_xy[0], touch.y - self._last_xy[1]) < 3.0:
            return True
        lx, ly = self._to_logical(touch.x, touch.y)
        self._active_stroke.points.append([lx, ly, 1.0])
        self._last_xy = (touch.x, touch.y)
        self.redraw()
        return True

    def on_touch_up(self, touch):
        if touch.grab_current is not self:
            return super().on_touch_up(touch)
        touch.ungrab(self)
        if self._active_stroke:
            self.drawing_data.strokes.append(self._active_stroke)
            self._active_stroke = None
            self._last_xy = None
            self.history.push([s.to_dict() for s in self.drawing_data.strokes])
            self.redraw()
            if self.on_change:
                self.on_change()
        return True


class MobileDrawingView(BoxLayout):
    """Panel móvil de dibujo con herramientas, colores y acciones."""

    def __init__(
        self,
        theme_name: str,
        on_save: Callable[[DrawingData], None],
        on_close: Callable[[], None],
        **kwargs,
    ) -> None:
        super().__init__(orientation="vertical", spacing=4, padding=6, **kwargs)
        self.theme = get_theme(theme_name)
        self.on_save = on_save
        self.on_close = on_close
        self._tool_buttons: dict[str, Button] = {}

        # Barra superior: volver, deshacer, rehacer, limpiar, guardar
        top = BoxLayout(size_hint_y=None, height=48, spacing=6)
        btn_back = self._btn("← Texto", self._save_and_close)
        btn_undo = self._btn("Deshacer", lambda *_: self.canvas_widget.undo())
        btn_redo = self._btn("Rehacer", lambda *_: self.canvas_widget.redo())
        btn_clear = self._btn("Limpiar", lambda *_: self.canvas_widget.clear_all())
        btn_save = self._btn("Guardar", lambda *_: self.on_save(self.canvas_widget.drawing_data), accent=True)
        for b in (btn_back, btn_undo, btn_redo, btn_clear, btn_save):
            top.add_widget(b)
        self.add_widget(top)

        # Fila de herramientas: lápiz, bolígrafo, pincel, marcador, goma
        tools = BoxLayout(size_hint_y=None, height=44, spacing=4)
        for tool_id in ("pencil", "pen", "brush", "marker", "eraser"):
            spec = TOOL_DEFINITIONS[tool_id]
            btn = self._btn(spec["label"], lambda _b, tid=tool_id: self._select_tool(tid), accent=(tool_id == "pen"))
            self._tool_buttons[tool_id] = btn
            tools.add_widget(btn)
        self.add_widget(tools)

        # Fila de colores + selector libre
        colors = BoxLayout(size_hint_y=None, height=40, spacing=4)
        for hex_col, _name in INK_SWATCHES[:7]:
            sw = Button(
                background_normal="",
                background_color=hex_to_rgba_float(hex_col, 1.0),
                size_hint_x=1,
            )
            sw.bind(on_release=lambda _b, c=hex_col: self._select_color(c))
            colors.add_widget(sw)
        btn_pick = self._btn("Color+", self._open_color_picker)
        btn_pick.size_hint_x = 1.6
        colors.add_widget(btn_pick)
        self.add_widget(colors)

        # Grosor
        size_row = BoxLayout(size_hint_y=None, height=34, spacing=8, padding=(6, 0))
        size_row.add_widget(Label(text="Grosor", size_hint_x=None, width=60, color=hex_to_rgba_float(self.theme["text_secondary"], 1.0)))
        self.size_slider = Slider(min=1, max=60, value=float(TOOL_DEFINITIONS["pen"]["default_size"]))
        self.size_slider.bind(value=lambda _s, v: setattr(self.canvas_widget, "current_size", float(v)))
        size_row.add_widget(self.size_slider)
        self.add_widget(size_row)

        # Lienzo
        self.canvas_widget = KivyDrawingCanvas()
        self.add_widget(self.canvas_widget)

    def _btn(self, text: str, callback, accent: bool = False) -> Button:
        bg = self.theme["accent"] if accent else self.theme["bg_surface"]
        fg = self.theme["accent_text"] if accent else self.theme["text_primary"]
        b = Button(
            text=text,
            background_normal="",
            background_color=hex_to_rgba_float(bg, 1.0),
            color=hex_to_rgba_float(fg, 1.0),
            font_size="13sp",
            bold=accent,
        )
        b.bind(on_release=callback)
        return b

    def load_drawing(self, raw_drawing: dict) -> None:
        self.canvas_widget.load_drawing(raw_drawing)

    def _select_tool(self, tool_id: str) -> None:
        self.canvas_widget.set_tool(tool_id)
        self.size_slider.value = float(TOOL_DEFINITIONS[tool_id]["default_size"])
        for tid, btn in self._tool_buttons.items():
            active = tid == tool_id
            bg = self.theme["accent"] if active else self.theme["bg_surface"]
            fg = self.theme["accent_text"] if active else self.theme["text_primary"]
            btn.background_color = hex_to_rgba_float(bg, 1.0)
            btn.color = hex_to_rgba_float(fg, 1.0)
            btn.bold = active

    def _select_color(self, hex_col: str) -> None:
        self.canvas_widget.set_color(hex_col)
        if self.canvas_widget.current_tool == "eraser":
            self._select_tool("pen")

    def _open_color_picker(self, _btn) -> None:
        layout = BoxLayout(orientation="vertical", spacing=8, padding=8)
        picker = ColorPicker()
        picker.color = hex_to_rgba_float(self.canvas_widget.current_color, 1.0)
        layout.add_widget(picker)
        apply_btn = self._btn("Usar este color", lambda *_: None, accent=True)
        apply_btn.size_hint_y = None
        apply_btn.height = 46
        layout.add_widget(apply_btn)
        popup = Popup(title="Selector de color", content=layout, size_hint=(0.92, 0.78))

        def confirm(*_):
            r, g, b, _ = picker.color
            hex_col = f"#{int(r * 255):02X}{int(g * 255):02X}{int(b * 255):02X}"
            self._select_color(hex_col)
            popup.dismiss()

        apply_btn.bind(on_release=confirm)
        popup.open()

    def _save_and_close(self, _btn) -> None:
        self.on_save(self.canvas_widget.drawing_data)
        self.on_close()
