"""Modelos de datos, validación y ordenamiento para NoteHurts."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import re
from typing import Any, Dict, List, Optional, Tuple
import uuid

DEFAULT_CANVAS_WIDTH = 1200.0
DEFAULT_CANVAS_HEIGHT = 800.0
MAX_TITLE_LENGTH = 240
MAX_CONTENT_LENGTH = 500_000
MAX_STROKES_PER_NOTE = 4_000
MAX_POINTS_PER_STROKE = 6_000
MAX_TAGS_COUNT = 20

HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")

# Definición editorial de herramientas de dibujo compartida entre clientes.
TOOL_DEFINITIONS: Dict[str, Dict[str, Any]] = {
    "pencil": {
        "id": "pencil",
        "label": "Lápiz",
        "default_size": 2.4,
        "min_size": 1.0,
        "max_size": 10.0,
        "opacity": 0.72,
        "default_color": "#3A3631",
        "description": "Trazo fino y suave estilo grafito",
    },
    "pen": {
        "id": "pen",
        "label": "Bolígrafo",
        "default_size": 3.0,
        "min_size": 1.0,
        "max_size": 14.0,
        "opacity": 1.0,
        "default_color": "#1F1D1A",
        "description": "Línea precisa y uniforme de tinta",
    },
    "brush": {
        "id": "brush",
        "label": "Pincel",
        "default_size": 10.0,
        "min_size": 3.0,
        "max_size": 42.0,
        "opacity": 0.88,
        "default_color": "#C2412D",
        "description": "Trazo expresivo y orgánico con halo suave",
    },
    "marker": {
        "id": "marker",
        "label": "Marcador",
        "default_size": 22.0,
        "min_size": 8.0,
        "max_size": 64.0,
        "opacity": 0.30,
        "default_color": "#E5B84B",
        "description": "Resaltador translúcido para destacar",
    },
    "eraser": {
        "id": "eraser",
        "label": "Goma",
        "default_size": 24.0,
        "min_size": 6.0,
        "max_size": 80.0,
        "opacity": 1.0,
        "default_color": "#FCFBF8",
        "description": "Borra trazos del lienzo",
    },
}

VALID_TOOLS = tuple(TOOL_DEFINITIONS.keys())

SORT_OPTIONS: List[Tuple[str, str]] = [
    ("updated_desc", "Fecha de edición (reciente → antigua)"),
    ("updated_asc", "Fecha de edición (antigua → reciente)"),
    ("created_desc", "Fecha de creación (reciente → antigua)"),
    ("created_asc", "Fecha de creación (antigua → reciente)"),
    ("title_asc", "Título (A → Z)"),
    ("title_desc", "Título (Z → A)"),
]

VALID_SORT_KEYS = {k for k, _ in SORT_OPTIONS}


def new_id() -> str:
    """Genera un identificador UUIDv4 en texto."""
    return str(uuid.uuid4())


def utc_now_iso() -> str:
    """Retorna la marca de tiempo UTC actual en formato ISO-8601 ordenable."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def parse_iso_timestamp(value: Optional[str]) -> float:
    """Convierte ISO-8601 UTC a timestamp Unix para comparaciones seguras."""
    if not value or not isinstance(value, str):
        return 0.0
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return 0.0


def is_valid_hex_color(color: Any) -> bool:
    return isinstance(color, str) and bool(HEX_COLOR_RE.match(color))


@dataclass
class Stroke:
    """Trazo vectorial independiente del dispositivo."""

    tool: str
    color: str
    size: float
    opacity: float
    points: List[List[float]] = field(default_factory=list)
    id: str = field(default_factory=new_id)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "tool": self.tool,
            "color": self.color,
            "size": round(float(self.size), 2),
            "opacity": round(float(self.opacity), 3),
            "points": [
                [round(float(p[0]), 2), round(float(p[1]), 2), round(float(p[2] if len(p) > 2 else 1.0), 3)]
                for p in self.points
            ],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Stroke":
        tool = data.get("tool", "pen")
        if tool not in VALID_TOOLS:
            raise ValueError(f"Herramienta no válida: {tool}")
        default_spec = TOOL_DEFINITIONS[tool]
        color = data.get("color", default_spec["default_color"])
        if not is_valid_hex_color(color):
            color = default_spec["default_color"]
        size = float(data.get("size", default_spec["default_size"]))
        size = max(1.0, min(120.0, size))
        opacity = float(data.get("opacity", default_spec["opacity"]))
        opacity = max(0.05, min(1.0, opacity))
        raw_points = data.get("points") or []
        if len(raw_points) > MAX_POINTS_PER_STROKE:
            raise ValueError("El trazo excede el máximo de puntos permitido")
        points: List[List[float]] = []
        for p in raw_points:
            if not isinstance(p, (list, tuple)) or len(p) < 2:
                continue
            x = float(p[0])
            y = float(p[1])
            pressure = float(p[2]) if len(p) >= 3 else 1.0
            pressure = max(0.1, min(1.0, pressure))
            points.append([x, y, pressure])
        stroke_id = str(data.get("id") or new_id())[:64]
        return cls(id=stroke_id, tool=tool, color=color.upper(), size=size, opacity=opacity, points=points)


@dataclass
class DrawingData:
    """Contenedor vectorial de los dibujos asociados a una nota."""

    width: float = DEFAULT_CANVAS_WIDTH
    height: float = DEFAULT_CANVAS_HEIGHT
    background: str = "#FCFBF8"
    strokes: List[Stroke] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "width": round(float(self.width), 1),
            "height": round(float(self.height), 1),
            "background": self.background if is_valid_hex_color(self.background) else "#FCFBF8",
            "strokes": [s.to_dict() for s in self.strokes],
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, separators=(",", ":"))

    @property
    def is_empty(self) -> bool:
        return len(self.strokes) == 0

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> "DrawingData":
        if not data:
            return cls()
        width = max(200.0, min(4000.0, float(data.get("width", DEFAULT_CANVAS_WIDTH))))
        height = max(200.0, min(4000.0, float(data.get("height", DEFAULT_CANVAS_HEIGHT))))
        background = data.get("background", "#FCFBF8")
        if not is_valid_hex_color(background):
            background = "#FCFBF8"
        raw_strokes = data.get("strokes") or []
        if len(raw_strokes) > MAX_STROKES_PER_NOTE:
            raise ValueError("El dibujo excede el máximo de trazos permitido")
        strokes = [Stroke.from_dict(s) for s in raw_strokes if isinstance(s, dict)]
        return cls(width=width, height=height, background=background.upper(), strokes=strokes)

    @classmethod
    def from_json(cls, raw: Optional[str]) -> "DrawingData":
        if not raw:
            return cls()
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return cls()
        if not isinstance(data, dict):
            return cls()
        try:
            return cls.from_dict(data)
        except (ValueError, TypeError):
            return cls()


def validate_drawing_dict(data: Any) -> Dict[str, Any]:
    """Valida y normaliza un diccionario de dibujo proveniente de un cliente."""
    if data is None:
        return DrawingData().to_dict()
    if isinstance(data, str):
        if not data.strip():
            return DrawingData().to_dict()
        data = json.loads(data)
    if not isinstance(data, dict):
        raise ValueError("drawing debe ser un objeto JSON")
    return DrawingData.from_dict(data).to_dict()


@dataclass
class Note:
    """Nota principal con texto, metadatos, fijado, borrado lógico y dibujo."""

    id: str = field(default_factory=new_id)
    title: str = ""
    content: str = ""
    drawing: Dict[str, Any] = field(default_factory=lambda: DrawingData().to_dict())
    is_pinned: bool = False
    color_tag: str = ""
    tags: List[str] = field(default_factory=list)
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
    deleted_at: Optional[str] = None
    revision: int = 1
    server_version: int = 0
    is_dirty: bool = True

    @property
    def has_drawing(self) -> bool:
        strokes = self.drawing.get("strokes") if isinstance(self.drawing, dict) else None
        return bool(strokes)

    @property
    def display_title(self) -> str:
        t = (self.title or "").strip()
        if t:
            return t
        first_line = (self.content or "").strip().splitlines()
        if first_line and first_line[0].strip():
            return first_line[0].strip()[:60]
        if self.has_drawing:
            return "Boceto sin título"
        return "Nota sin título"

    @property
    def preview_text(self) -> str:
        clean = " ".join((self.content or "").split())
        if clean:
            return clean[:120]
        if self.has_drawing:
            count = len(self.drawing.get("strokes", []))
            return f"Incluye dibujo ({count} trazo{'s' if count != 1 else ''})"
        return "Sin contenido aún"

    def drawing_json(self) -> str:
        return json.dumps(self.drawing or DrawingData().to_dict(), ensure_ascii=False, separators=(",", ":"))

    def to_sync_dict(self) -> Dict[str, Any]:
        """Representación enviada por red durante la sincronización."""
        return {
            "id": self.id,
            "title": self.title,
            "content": self.content,
            "drawing": self.drawing or DrawingData().to_dict(),
            "is_pinned": bool(self.is_pinned),
            "color_tag": self.color_tag or "",
            "tags": list(self.tags),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "deleted_at": self.deleted_at,
            "revision": int(self.revision),
            "server_version": int(self.server_version),
        }

    def clone(self) -> "Note":
        return Note(
            id=self.id,
            title=self.title,
            content=self.content,
            drawing=json.loads(self.drawing_json()),
            is_pinned=self.is_pinned,
            color_tag=self.color_tag,
            tags=list(self.tags),
            created_at=self.created_at,
            updated_at=self.updated_at,
            deleted_at=self.deleted_at,
            revision=self.revision,
            server_version=self.server_version,
            is_dirty=self.is_dirty,
        )

    @classmethod
    def from_dict(cls, data: Dict[str, Any], is_dirty: bool = False) -> "Note":
        drawing = validate_drawing_dict(data.get("drawing"))
        tags_raw = data.get("tags") or []
        if isinstance(tags_raw, str):
            try:
                tags_raw = json.loads(tags_raw)
            except json.JSONDecodeError:
                tags_raw = []
        tags = [str(t).strip()[:32] for t in tags_raw if str(t).strip()][:MAX_TAGS_COUNT]
        return cls(
            id=str(data.get("id") or new_id())[:64],
            title=str(data.get("title") or "")[:MAX_TITLE_LENGTH],
            content=str(data.get("content") or "")[:MAX_CONTENT_LENGTH],
            drawing=drawing,
            is_pinned=bool(data.get("is_pinned", False)),
            color_tag=str(data.get("color_tag") or "")[:16],
            tags=tags,
            created_at=str(data.get("created_at") or utc_now_iso()),
            updated_at=str(data.get("updated_at") or utc_now_iso()),
            deleted_at=str(data["deleted_at"]) if data.get("deleted_at") else None,
            revision=max(1, int(data.get("revision") or 1)),
            server_version=max(0, int(data.get("server_version") or 0)),
            is_dirty=is_dirty,
        )


def validate_note_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Valida rigurosamente una nota entrante en el servidor."""
    if not isinstance(payload, dict):
        raise ValueError("La nota debe ser un objeto JSON")
    note_id = str(payload.get("id") or "").strip()
    if not note_id or len(note_id) > 64 or not re.match(r"^[A-Za-z0-9._-]+$", note_id):
        raise ValueError("Identificador de nota inválido")
    title = payload.get("title", "")
    if not isinstance(title, str) or len(title) > MAX_TITLE_LENGTH:
        raise ValueError("Título inválido o demasiado largo")
    content = payload.get("content", "")
    if not isinstance(content, str) or len(content) > MAX_CONTENT_LENGTH:
        raise ValueError("Contenido inválido o demasiado largo")
    drawing = validate_drawing_dict(payload.get("drawing"))
    color_tag = str(payload.get("color_tag") or "")
    if color_tag and not is_valid_hex_color(color_tag):
        raise ValueError("Etiqueta de color inválida")
    tags_raw = payload.get("tags") or []
    if not isinstance(tags_raw, list) or len(tags_raw) > MAX_TAGS_COUNT:
        raise ValueError("Lista de etiquetas inválida")
    tags = [str(t).strip()[:32] for t in tags_raw if str(t).strip()]
    created_at = str(payload.get("created_at") or utc_now_iso())
    updated_at = str(payload.get("updated_at") or utc_now_iso())
    if parse_iso_timestamp(created_at) <= 0:
        created_at = utc_now_iso()
    if parse_iso_timestamp(updated_at) <= 0:
        updated_at = utc_now_iso()
    deleted_at_raw = payload.get("deleted_at")
    deleted_at = None
    if deleted_at_raw:
        deleted_at = str(deleted_at_raw)
        if parse_iso_timestamp(deleted_at) <= 0:
            deleted_at = utc_now_iso()
    revision = max(1, min(1_000_000_000, int(payload.get("revision") or 1)))
    return {
        "id": note_id,
        "title": title,
        "content": content,
        "drawing": drawing,
        "is_pinned": bool(payload.get("is_pinned", False)),
        "color_tag": color_tag.upper() if color_tag else "",
        "tags": tags,
        "created_at": created_at,
        "updated_at": updated_at,
        "deleted_at": deleted_at,
        "revision": revision,
    }


def sort_notes(notes: List[Note], sort_by: str = "updated_desc") -> List[Note]:
    """Ordena notas manteniendo siempre las fijadas al principio."""
    if sort_by not in VALID_SORT_KEYS:
        sort_by = "updated_desc"

    def key_fn(n: Note):
        if sort_by == "updated_asc":
            return parse_iso_timestamp(n.updated_at)
        if sort_by == "created_desc":
            return -parse_iso_timestamp(n.created_at)
        if sort_by == "created_asc":
            return parse_iso_timestamp(n.created_at)
        if sort_by == "title_asc":
            return n.display_title.lower()
        if sort_by == "title_desc":
            # Invierte alfabéticamente con tupla en segunda fase
            return n.display_title.lower()
        return -parse_iso_timestamp(n.updated_at)

    pinned = [n for n in notes if n.is_pinned and not n.deleted_at]
    regular = [n for n in notes if not n.is_pinned and not n.deleted_at]

    if sort_by == "title_desc":
        pinned.sort(key=lambda n: n.display_title.lower(), reverse=True)
        regular.sort(key=lambda n: n.display_title.lower(), reverse=True)
    else:
        pinned.sort(key=key_fn)
        regular.sort(key=key_fn)
    return pinned + regular
