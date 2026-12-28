"""Punto de entrada unificado para el cliente de escritorio NoteHurts."""

from __future__ import annotations

import argparse
from pathlib import Path
import platform
import sys

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))


def _can_use_gtk4() -> bool:
    if platform.system().lower() == "windows":
        return False
    try:
        import gi

        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        return True
    except Exception:
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="NoteHurts — Gestor de notas y dibujo")
    parser.add_argument("--tk", action="store_true", help="Forzar interfaz Tkinter")
    parser.add_argument("--gtk4", action="store_true", help="Forzar interfaz GTK4/Libadwaita")
    args = parser.parse_args()

    if args.gtk4:
        from client_desktop.gtk4_app import run_gtk4

        return run_gtk4()
    if args.tk or not _can_use_gtk4():
        from client_desktop.tk_app import run_tk

        return run_tk()
    from client_desktop.gtk4_app import run_gtk4

    return run_gtk4()


if __name__ == "__main__":
    raise SystemExit(main())
