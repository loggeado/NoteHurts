"""Identidad visual Editorial Ink para NoteHurts (claro y oscuro)."""

from __future__ import annotations

from typing import Dict, List, Tuple

LIGHT_THEME: Dict[str, str] = {
    "name": "light",
    "bg_sidebar": "#F2EFE8",
    "bg_canvas": "#FCFBF8",
    "bg_surface": "#FFFFFF",
    "bg_surface_alt": "#EAE5DA",
    "bg_selected": "#E9E3D7",
    "bg_hover": "#ECE8DF",
    "border": "#DFD9CC",
    "border_strong": "#CBC3B2",
    "text_primary": "#1F1D1A",
    "text_secondary": "#676057",
    "text_muted": "#928A7F",
    "accent": "#C2412D",
    "accent_hover": "#A53422",
    "accent_soft": "#F7E6E2",
    "accent_text": "#FFFFFF",
    "pin": "#B27A1E",
    "pin_soft": "#FBF1DC",
    "success": "#2C6E51",
    "success_soft": "#E5F2EB",
    "danger": "#B42318",
    "danger_soft": "#FDECEB",
    "drawing_paper": "#FCFBF8",
    "drawing_grid": "#EAE4D8",
}

DARK_THEME: Dict[str, str] = {
    "name": "dark",
    "bg_sidebar": "#171614",
    "bg_canvas": "#201E1B",
    "bg_surface": "#272420",
    "bg_surface_alt": "#302C27",
    "bg_selected": "#34302A",
    "bg_hover": "#2B2823",
    "border": "#3A352E",
    "border_strong": "#4D463D",
    "text_primary": "#EDE8DF",
    "text_secondary": "#A79F93",
    "text_muted": "#7A7368",
    "accent": "#E0634D",
    "accent_hover": "#EC7661",
    "accent_soft": "#3D241F",
    "accent_text": "#FFFFFF",
    "pin": "#D9A441",
    "pin_soft": "#372E1C",
    "success": "#58B387",
    "success_soft": "#1C3328",
    "danger": "#F06A5E",
    "danger_soft": "#3B1E1B",
    "drawing_paper": "#FCFBF8",  # El papel de dibujo se mantiene cálido/legible para respetar los colores de tinta
    "drawing_grid": "#EAE4D8",
}

# Paleta curada de tintas para el selector rápido del lienzo de dibujo
INK_SWATCHES: List[Tuple[str, str]] = [
    ("#1F1D1A", "Tinta carbón"),
    ("#4E4942", "Grafito"),
    ("#8B8175", "Ceniza"),
    ("#C2412D", "Bermellón"),
    ("#D97724", "Ocre cálido"),
    ("#E5B84B", "Ámbar"),
    ("#2C6E51", "Salvia"),
    ("#1F5F8B", "Azul prusia"),
    ("#5B4B8A", "Índigo"),
    ("#9D3C67", "Ciruela"),
]

# Etiquetas sutiles opcionales para notas
NOTE_COLOR_TAGS: List[Tuple[str, str]] = [
    ("", "Sin marca"),
    ("#C2412D", "Terracota"),
    ("#B27A1E", "Ámbar"),
    ("#2C6E51", "Salvia"),
    ("#1F5F8B", "Azul"),
    ("#6A4E85", "Uva"),
]


def get_theme(name: str = "light") -> Dict[str, str]:
    return DARK_THEME if name == "dark" else LIGHT_THEME


def hex_to_rgb_float(color: str) -> Tuple[float, float, float]:
    """Convierte '#RRGGBB' a tupla (r, g, b) en rango 0..1."""
    clean = (color or "#1F1D1A").lstrip("#")
    if len(clean) != 6:
        return (0.12, 0.11, 0.10)
    try:
        r = int(clean[0:2], 16) / 255.0
        g = int(clean[2:4], 16) / 255.0
        b = int(clean[4:6], 16) / 255.0
        return (r, g, b)
    except ValueError:
        return (0.12, 0.11, 0.10)


def hex_to_rgba_float(color: str, alpha: float = 1.0) -> Tuple[float, float, float, float]:
    r, g, b = hex_to_rgb_float(color)
    return (r, g, b, max(0.0, min(1.0, float(alpha))))
