"""Resolución determinista de conflictos de sincronización (Last-Write-Wins + revisión)."""

from __future__ import annotations

from typing import Any, Dict, Tuple

from .models import parse_iso_timestamp


def resolve_note_conflict(
    existing: Dict[str, Any],
    incoming: Dict[str, Any],
) -> Tuple[str, Dict[str, Any]]:
    """Compara dos versiones de una misma nota.

    Retorna ("incoming" | "existing", ganador).
    Prioriza `updated_at` más reciente; en empate desempata por `revision` y
    finalmente por `deleted_at` (evitar resurrecciones accidentales).
    """
    existing_ts = parse_iso_timestamp(existing.get("updated_at"))
    incoming_ts = parse_iso_timestamp(incoming.get("updated_at"))

    if incoming_ts > existing_ts + 0.0005:
        return "incoming", incoming
    if existing_ts > incoming_ts + 0.0005:
        return "existing", existing

    existing_rev = int(existing.get("revision") or 0)
    incoming_rev = int(incoming.get("revision") or 0)
    if incoming_rev > existing_rev:
        return "incoming", incoming
    if existing_rev > incoming_rev:
        return "existing", existing

    if bool(incoming.get("deleted_at")) and not bool(existing.get("deleted_at")):
        return "incoming", incoming
    return "existing", existing
