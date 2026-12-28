"""Pruebas automatizadas completas para NoteHurts (core, seguridad, sync E2E y dibujo)."""

from __future__ import annotations

import asyncio
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest

from aiohttp import web

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from client_core.api_client import NoteHurtsApiClient
from client_core.controller import AppController
from server.app import create_app
from server.config import ServerConfig
from server.rate_limit import SlidingWindowRateLimiter
from server.security import (
    create_access_token,
    hash_password,
    verify_access_token,
    verify_password,
)
from shared.history import HistoryStack
from shared.models import (
    DrawingData,
    Note,
    Stroke,
    TOOL_DEFINITIONS,
    sort_notes,
    validate_note_payload,
)
from shared.sync_engine import resolve_note_conflict


class TestSharedAndSecurity(unittest.TestCase):
    def test_drawing_tools_and_serialization(self):
        drawing = DrawingData()
        for idx, tool in enumerate(("pencil", "pen", "brush", "marker", "eraser")):
            spec = TOOL_DEFINITIONS[tool]
            drawing.strokes.append(
                Stroke(
                    tool=tool,
                    color=spec["default_color"],
                    size=spec["default_size"],
                    opacity=spec["opacity"],
                    points=[[10 + idx * 10, 20, 1.0], [80 + idx * 10, 120, 0.8]],
                )
            )
        roundtrip = DrawingData.from_json(drawing.to_json())
        self.assertEqual(len(roundtrip.strokes), 5)
        self.assertEqual([s.tool for s in roundtrip.strokes], ["pencil", "pen", "brush", "marker", "eraser"])

    def test_history_undo_redo(self):
        h = HistoryStack(initial_state={"t": "v1"})
        h.push({"t": "v2"})
        h.push({"t": "v3"})
        self.assertTrue(h.can_undo)
        self.assertFalse(h.can_redo)
        self.assertEqual(h.undo(), {"t": "v2"})
        self.assertEqual(h.undo(), {"t": "v1"})
        self.assertIsNone(h.undo())
        self.assertEqual(h.redo(), {"t": "v2"})
        h.push({"t": "v2-branch"})
        self.assertFalse(h.can_redo)

    def test_sorting_and_pinning(self):
        n1 = Note(title="Zeta", created_at="2026-01-01T10:00:00Z", updated_at="2026-01-05T10:00:00Z")
        n2 = Note(title="Alfa", created_at="2026-01-03T10:00:00Z", updated_at="2026-01-02T10:00:00Z", is_pinned=True)
        n3 = Note(title="Beta", created_at="2026-01-02T10:00:00Z", updated_at="2026-01-04T10:00:00Z")

        by_upd_desc = sort_notes([n1, n2, n3], "updated_desc")
        self.assertEqual([n.title for n in by_upd_desc], ["Alfa", "Zeta", "Beta"])

        by_upd_asc = sort_notes([n1, n2, n3], "updated_asc")
        self.assertEqual([n.title for n in by_upd_asc], ["Alfa", "Beta", "Zeta"])

        by_created_desc = sort_notes([n1, n2, n3], "created_desc")
        self.assertEqual([n.title for n in by_created_desc], ["Alfa", "Beta", "Zeta"])

        by_title_desc = sort_notes([n1, n2, n3], "title_desc")
        self.assertEqual([n.title for n in by_title_desc], ["Alfa", "Zeta", "Beta"])

    def test_password_and_jwt_security(self):
        pw = "ClaveSuperSegura!2026"
        hashed = hash_password(pw)
        self.assertTrue(hashed.startswith("scrypt$"))
        self.assertTrue(verify_password(pw, hashed))
        self.assertFalse(verify_password("otra-clave", hashed))

        secret = "s" * 48
        tok = create_access_token("user-1", "ana", secret, 60)
        payload = verify_access_token(tok, secret)
        self.assertIsNotNone(payload)
        self.assertEqual(payload["sub"], "user-1")
        # Manipulación de firma debe fallar
        tampered = tok[:-2] + ("AA" if tok[-2:] != "AA" else "BB")
        self.assertIsNone(verify_access_token(tampered, secret))
        # Token expirado debe fallar
        expired = create_access_token("user-1", "ana", secret, -5)
        self.assertIsNone(verify_access_token(expired, secret))

    def test_rate_limiter(self):
        rl = SlidingWindowRateLimiter(max_requests=3, window_seconds=10)
        self.assertTrue(rl.allow("ip1")[0])
        self.assertTrue(rl.allow("ip1")[0])
        self.assertTrue(rl.allow("ip1")[0])
        allowed, retry = rl.allow("ip1")
        self.assertFalse(allowed)
        self.assertGreaterEqual(retry, 1)

    def test_conflict_resolution(self):
        older = {"updated_at": "2026-01-01T10:00:00Z", "revision": 1, "deleted_at": None}
        newer = {"updated_at": "2026-01-01T10:00:05Z", "revision": 1, "deleted_at": None}
        winner, _ = resolve_note_conflict(older, newer)
        self.assertEqual(winner, "incoming")
        winner2, _ = resolve_note_conflict(newer, older)
        self.assertEqual(winner2, "existing")

    def test_note_validation_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            validate_note_payload({"id": "bad id with spaces!", "title": "x", "content": ""})
        with self.assertRaises(ValueError):
            validate_note_payload({"id": "ok-1", "color_tag": "not-a-color"})


class _ServerThread:
    """Levanta el servidor aiohttp real en un hilo y puerto efímero."""

    def __init__(self, db_path: str) -> None:
        self.cfg = ServerConfig(
            env="development",
            host="127.0.0.1",
            port=0,
            db_path=db_path,
            secret_key="test-secret-key-" + "x" * 40,
            access_token_ttl_seconds=300,
            refresh_token_ttl_seconds=3600,
            max_body_bytes=5 * 1024 * 1024,
            cors_origins=(),
            trust_proxy_headers=False,
            auth_rate_limit=100,
            auth_rate_window_seconds=60,
            api_rate_limit=500,
            api_rate_window_seconds=60,
            ssl_cert_path="",
            ssl_key_path="",
            log_level="WARNING",
        )
        self.loop: asyncio.AbstractEventLoop | None = None
        self.runner: web.AppRunner | None = None
        self.port = 0
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> None:
        self._thread.start()
        self._ready.wait(timeout=10)

    def _run(self) -> None:
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        app = create_app(self.cfg)
        self.runner = web.AppRunner(app)
        self.loop.run_until_complete(self.runner.setup())
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        self.loop.run_until_complete(site.start())
        sockets = site._server.sockets
        self.port = sockets[0].getsockname()[1]
        self._ready.set()
        self.loop.run_forever()

    def stop(self) -> None:
        if self.loop and self.runner:
            fut = asyncio.run_coroutine_threadsafe(self.runner.cleanup(), self.loop)
            fut.result(timeout=5)
            self.loop.call_soon_threadsafe(self.loop.stop)
            self._thread.join(timeout=5)


class TestEndToEndSync(unittest.TestCase):
    def test_offline_to_online_two_device_sync_and_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            srv = _ServerThread(str(Path(tmp) / "server.db"))
            srv.start()
            try:
                client_a = AppController(db_path=Path(tmp) / "client_a.db")
                client_b = AppController(db_path=Path(tmp) / "client_b.db")
                client_c = AppController(db_path=Path(tmp) / "client_c.db")

                # 1. Cliente A trabaja completamente offline
                n1 = client_a.create_note("Lista de ideas", "Primera versión")
                client_a.update_note_text(n1.id, "Lista de ideas", "Segunda versión")
                undone = client_a.undo_note(n1.id)
                self.assertEqual(undone.content, "Primera versión")
                redone = client_a.redo_note(n1.id)
                self.assertEqual(redone.content, "Segunda versión")

                drawing = DrawingData()
                drawing.strokes.append(
                    Stroke(tool="marker", color="#E5B84B", size=20, opacity=0.3, points=[[50, 50, 1], [250, 80, 1]])
                )
                client_a.save_drawing(n1.id, drawing)
                n2 = client_a.create_note("Temporal", "Se borrará desde B")

                # 2. Cliente A crea cuenta y sube sus notas locales automáticamente
                ok, msg = client_a.register_account(srv.base_url, "valeria", "valeria@ejemplo.com", "Secreto123!")
                self.assertTrue(ok, msg)
                self.assertEqual(client_a.pending_sync_count, 0)

                # 3. Cliente B inicia sesión en la misma cuenta y descarga todo
                ok_b, msg_b = client_b.login_account(srv.base_url, "valeria", "Secreto123!")
                self.assertTrue(ok_b, msg_b)
                b_notes = {n.title: n for n in client_b.list_notes()}
                self.assertIn("Lista de ideas", b_notes)
                self.assertTrue(b_notes["Lista de ideas"].has_drawing)
                self.assertEqual(b_notes["Lista de ideas"].drawing["strokes"][0]["tool"], "marker")

                # 4. Cliente B edita, fija y borra n2
                time.sleep(0.01)
                client_b.update_note_text(n1.id, "Lista de ideas", "Editado desde Android/B")
                client_b.toggle_pin(n1.id)
                client_b.delete_note(n2.id)
                res_b = client_b.sync_now()
                self.assertTrue(res_b.ok, res_b.message)

                # 5. Cliente A sincroniza y recibe los cambios de B + borrado lógico
                res_a = client_a.sync_now()
                self.assertTrue(res_a.ok, res_a.message)
                a_notes = {n.id: n for n in client_a.list_notes()}
                self.assertIn(n1.id, a_notes)
                self.assertEqual(a_notes[n1.id].content, "Editado desde Android/B")
                self.assertTrue(a_notes[n1.id].is_pinned)
                self.assertNotIn(n2.id, a_notes)

                # 6. Aislamiento de cuentas: Usuario C no ve las notas de Valeria
                ok_c, msg_c = client_c.register_account(srv.base_url, "diego", "diego@ejemplo.com", "OtraClave123!")
                self.assertTrue(ok_c, msg_c)
                c_titles = {n.title for n in client_c.list_notes()}
                self.assertNotIn("Lista de ideas", c_titles)

                # 7. Rotación y detección de reutilización (replay) de refresh token
                api_replay = NoteHurtsApiClient(srv.base_url)
                login_res = api_replay.login("valeria", "Secreto123!")
                old_refresh = login_res["refresh_token"]
                rotated = api_replay.refresh()
                self.assertNotEqual(old_refresh, rotated["refresh_token"])

                # Intentar reusar el token viejo debe fallar y revocar la familia
                attacker = NoteHurtsApiClient(srv.base_url, refresh_token=old_refresh)
                with self.assertRaises(Exception):
                    attacker.refresh()
                with self.assertRaises(Exception):
                    api_replay.refresh()

                client_a.close()
                client_b.close()
                client_c.close()
            finally:
                srv.stop()


if __name__ == "__main__":
    unittest.main(verbosity=2)
