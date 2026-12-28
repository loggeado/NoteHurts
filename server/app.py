"""Servidor HTTPS seguro de producción para NoteHurts (aiohttp + SQLite WAL)."""

from __future__ import annotations

import logging
import os
import sqlite3
import ssl
import sys
from pathlib import Path
from typing import Any, Dict, Optional

from aiohttp import web

# Permite ejecutar `python -m server.app` o `python server/app.py`
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from shared.models import utc_now_iso, validate_note_payload
from server.config import ServerConfig, load_config
from server.db import ServerDatabase
from server.rate_limit import SlidingWindowRateLimiter
from server.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_token,
    validate_email,
    validate_password,
    validate_username,
    verify_access_token,
    verify_password,
)

LOGGER = logging.getLogger("notehurts.server")
MAX_NOTES_PER_SYNC = 500
CONFIG_KEY = web.AppKey("config", ServerConfig)
DB_KEY = web.AppKey("db", ServerDatabase)


def _json_error(status: int, code: str, message: str, extra: Optional[Dict[str, Any]] = None) -> web.Response:
    payload: Dict[str, Any] = {"error": code, "message": message}
    if extra:
        payload.update(extra)
    return web.json_response(payload, status=status)


def _client_ip(request: web.Request, config: ServerConfig) -> str:
    if config.trust_proxy_headers:
        forwarded = request.headers.get("X-Forwarded-For", "").strip()
        if forwarded:
            return forwarded.split(",")[0].strip()
        real_ip = request.headers.get("X-Real-IP", "").strip()
        if real_ip:
            return real_ip
    return request.remote or "unknown"


async def _read_json(request: web.Request) -> Dict[str, Any]:
    try:
        data = await request.json()
    except Exception:
        raise web.HTTPBadRequest(text="JSON inválido")
    if not isinstance(data, dict):
        raise web.HTTPBadRequest(text="El cuerpo debe ser un objeto JSON")
    return data


def _extract_bearer(request: web.Request) -> str:
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        return auth[7:].strip()
    return ""


def _issue_session_tokens(
    db: ServerDatabase,
    config: ServerConfig,
    user: Dict[str, Any],
    device_name: str = "",
) -> Dict[str, Any]:
    access_token = create_access_token(
        user["id"], user["username"], config.secret_key, config.access_token_ttl_seconds
    )
    refresh_token = generate_refresh_token()
    db.create_session(
        user_id=user["id"],
        refresh_token_hash=hash_token(refresh_token),
        ttl_seconds=config.refresh_token_ttl_seconds,
        device_name=device_name,
    )
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "expires_in": config.access_token_ttl_seconds,
        "token_type": "Bearer",
        "user": {
            "id": user["id"],
            "username": user["username"],
            "email": user["email"],
            "display_name": user.get("display_name") or user["username"],
            "sync_version": int(user.get("sync_version") or 0),
        },
    }


def create_app(config: Optional[ServerConfig] = None) -> web.Application:
    cfg = config or load_config()
    db = ServerDatabase(cfg.db_path)
    auth_limiter = SlidingWindowRateLimiter(cfg.auth_rate_limit, cfg.auth_rate_window_seconds)
    api_limiter = SlidingWindowRateLimiter(cfg.api_rate_limit, cfg.api_rate_window_seconds)

    @web.middleware
    async def security_and_errors_middleware(request: web.Request, handler):
        # Protección CORS explícita
        origin = request.headers.get("Origin", "")
        cors_allowed = bool(origin and ("*" in cfg.cors_origins or origin in cfg.cors_origins))

        if request.method == "OPTIONS":
            resp = web.Response(status=204)
        else:
            ip = _client_ip(request, cfg)
            is_auth_route = request.path.startswith("/api/auth/") and request.path != "/api/auth/me"
            limiter = auth_limiter if is_auth_route else api_limiter
            allowed, retry_after = limiter.allow(f"{ip}:{'auth' if is_auth_route else 'api'}")
            if not allowed and request.path != "/api/health":
                resp = _json_error(
                    429,
                    "rate_limited",
                    "Demasiadas solicitudes. Espera un momento e inténtalo de nuevo.",
                    {"retry_after": retry_after},
                )
                resp.headers["Retry-After"] = str(retry_after)
            else:
                try:
                    resp = await handler(request)
                except web.HTTPRequestEntityTooLarge:
                    resp = _json_error(413, "payload_too_large", "La solicitud supera el límite permitido.")
                except web.HTTPException as exc:
                    if exc.status >= 400:
                        resp = _json_error(exc.status, "http_error", exc.reason or exc.text or "Error HTTP")
                    else:
                        raise
                except Exception:
                    LOGGER.exception("Error inesperado en %s %s", request.method, request.path)
                    resp = _json_error(500, "internal_error", "Error interno del servidor.")

        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        resp.headers["Cache-Control"] = "no-store"
        if cfg.is_production or request.secure:
            resp.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains; preload"
        if cors_allowed:
            resp.headers["Access-Control-Allow-Origin"] = origin
            resp.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
            resp.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
            resp.headers["Vary"] = "Origin"
        return resp

    def require_auth(request: web.Request) -> Dict[str, Any]:
        token = _extract_bearer(request)
        payload = verify_access_token(token, cfg.secret_key)
        if not payload:
            raise web.HTTPUnauthorized(reason="Token inválido o expirado")
        user = db.get_user_by_id(payload["sub"])
        if not user:
            raise web.HTTPUnauthorized(reason="Cuenta no encontrada")
        return user

    # -------------------- Rutas públicas --------------------

    async def health(request: web.Request) -> web.Response:
        return web.json_response({"status": "ok", "service": "NoteHurts", "time": utc_now_iso()})

    async def register(request: web.Request) -> web.Response:
        body = await _read_json(request)
        try:
            username = validate_username(body.get("username", ""))
            email = validate_email(body.get("email", ""))
            password = validate_password(body.get("password", ""))
        except ValueError as exc:
            return _json_error(400, "validation_error", str(exc))

        display_name = str(body.get("display_name") or username).strip()[:64]
        device_name = str(body.get("device_name") or "").strip()[:80]
        pw_hash = hash_password(password)
        try:
            user = db.create_user(username, email, pw_hash, display_name)
        except sqlite3.IntegrityError:
            return _json_error(409, "account_exists", "El nombre de usuario o el correo ya están registrados.")

        LOGGER.info("Nueva cuenta creada: %s", username)
        return web.json_response(_issue_session_tokens(db, cfg, user, device_name), status=201)

    async def login(request: web.Request) -> web.Response:
        body = await _read_json(request)
        identifier = str(body.get("identifier") or body.get("username") or body.get("email") or "").strip()
        password = str(body.get("password") or "")
        device_name = str(body.get("device_name") or "").strip()[:80]

        if not identifier or not password:
            return _json_error(400, "validation_error", "Ingresa usuario/correo y contraseña.")

        user = db.get_user_by_identifier(identifier)
        if not user or not verify_password(password, user["password_hash"]):
            return _json_error(401, "invalid_credentials", "Credenciales incorrectas.")

        return web.json_response(_issue_session_tokens(db, cfg, user, device_name))

    async def refresh(request: web.Request) -> web.Response:
        body = await _read_json(request)
        raw_refresh = str(body.get("refresh_token") or "").strip()
        if not raw_refresh:
            return _json_error(400, "validation_error", "Falta refresh_token.")

        new_refresh = generate_refresh_token()
        user, status = db.rotate_session(
            old_hash=hash_token(raw_refresh),
            new_hash=hash_token(new_refresh),
            ttl_seconds=cfg.refresh_token_ttl_seconds,
        )
        if not user:
            return _json_error(401, f"refresh_{status}", "Sesión expirada o revocada. Inicia sesión nuevamente.")

        access_token = create_access_token(
            user["id"], user["username"], cfg.secret_key, cfg.access_token_ttl_seconds
        )
        return web.json_response(
            {
                "access_token": access_token,
                "refresh_token": new_refresh,
                "expires_in": cfg.access_token_ttl_seconds,
                "token_type": "Bearer",
                "user": {
                    "id": user["id"],
                    "username": user["username"],
                    "email": user["email"],
                    "display_name": user.get("display_name") or user["username"],
                    "sync_version": int(user.get("sync_version") or 0),
                },
            }
        )

    async def logout(request: web.Request) -> web.Response:
        body = await _read_json(request)
        if body.get("all_devices"):
            user = require_auth(request)
            db.revoke_all_sessions(user["id"])
        else:
            raw_refresh = str(body.get("refresh_token") or "").strip()
            if raw_refresh:
                db.revoke_session_by_hash(hash_token(raw_refresh))
        return web.json_response({"ok": True})

    # -------------------- Rutas autenticadas --------------------

    async def me(request: web.Request) -> web.Response:
        user = require_auth(request)
        stats = db.get_user_stats(user["id"])
        return web.json_response(
            {
                "user": {
                    "id": user["id"],
                    "username": user["username"],
                    "email": user["email"],
                    "display_name": user.get("display_name") or user["username"],
                    "created_at": user["created_at"],
                },
                "stats": stats,
            }
        )

    async def change_password(request: web.Request) -> web.Response:
        user = require_auth(request)
        body = await _read_json(request)
        current_pw = str(body.get("current_password") or "")
        new_pw_raw = str(body.get("new_password") or "")
        if not verify_password(current_pw, user["password_hash"]):
            return _json_error(401, "invalid_password", "La contraseña actual no coincide.")
        try:
            new_pw = validate_password(new_pw_raw)
        except ValueError as exc:
            return _json_error(400, "validation_error", str(exc))
        db.update_password(user["id"], hash_password(new_pw))
        return web.json_response(_issue_session_tokens(db, cfg, user, "password-change"))

    async def delete_account(request: web.Request) -> web.Response:
        user = require_auth(request)
        body = await _read_json(request)
        password = str(body.get("password") or "")
        if not verify_password(password, user["password_hash"]):
            return _json_error(401, "invalid_password", "Contraseña incorrecta.")
        db.delete_user(user["id"])
        return web.json_response({"ok": True})

    async def list_notes(request: web.Request) -> web.Response:
        user = require_auth(request)
        try:
            since = max(0, int(request.query.get("since_version", "0")))
        except ValueError:
            since = 0
        include_deleted = request.query.get("include_deleted", "0") in ("1", "true", "yes")
        notes, current_version = db.list_notes(user["id"], since, include_deleted)
        return web.json_response({"notes": notes, "server_version": current_version, "server_time": utc_now_iso()})

    async def put_note(request: web.Request) -> web.Response:
        user = require_auth(request)
        note_id = request.match_info["note_id"]
        body = await _read_json(request)
        body["id"] = note_id
        try:
            clean = validate_note_payload(body)
        except ValueError as exc:
            return _json_error(400, "validation_error", str(exc))
        status, saved = db.upsert_note(user["id"], clean)
        return web.json_response({"status": status, "note": saved})

    async def delete_note(request: web.Request) -> web.Response:
        user = require_auth(request)
        note_id = request.match_info["note_id"]
        saved = db.soft_delete_note(user["id"], note_id)
        if not saved:
            return _json_error(404, "not_found", "Nota no encontrada.")
        return web.json_response({"ok": True, "note": saved})

    async def sync(request: web.Request) -> web.Response:
        user = require_auth(request)
        body = await _read_json(request)
        try:
            last_version = max(0, int(body.get("last_version") or 0))
        except (ValueError, TypeError):
            last_version = 0
        raw_notes = body.get("notes") or []
        if not isinstance(raw_notes, list) or len(raw_notes) > MAX_NOTES_PER_SYNC:
            return _json_error(400, "validation_error", f"Máximo {MAX_NOTES_PER_SYNC} notas por sincronización.")

        validated = []
        for idx, item in enumerate(raw_notes):
            try:
                validated.append(validate_note_payload(item))
            except ValueError as exc:
                return _json_error(400, "validation_error", f"Nota #{idx + 1} inválida: {exc}")

        result = db.sync_notes(user["id"], last_version, validated)
        return web.json_response(result)

    async def on_cleanup(app: web.Application) -> None:
        db.close()

    app = web.Application(
        middlewares=[security_and_errors_middleware],
        client_max_size=cfg.max_body_bytes,
    )
    app[CONFIG_KEY] = cfg
    app[DB_KEY] = db
    app.on_cleanup.append(on_cleanup)

    app.add_routes(
        [
            web.get("/api/health", health),
            web.post("/api/auth/register", register),
            web.post("/api/auth/login", login),
            web.post("/api/auth/refresh", refresh),
            web.post("/api/auth/logout", logout),
            web.get("/api/auth/me", me),
            web.post("/api/auth/change-password", change_password),
            web.delete("/api/auth/account", delete_account),
            web.get("/api/notes", list_notes),
            web.put("/api/notes/{note_id}", put_note),
            web.delete("/api/notes/{note_id}", delete_note),
            web.post("/api/sync", sync),
        ]
    )
    return app


def _build_ssl_context(config: ServerConfig) -> Optional[ssl.SSLContext]:
    if not config.ssl_cert_path or not config.ssl_key_path:
        return None
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(config.ssl_cert_path, config.ssl_key_path)
    return ctx


def main() -> None:
    config = load_config()
    logging.basicConfig(
        level=getattr(logging, config.log_level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    ssl_ctx = _build_ssl_context(config)
    scheme = "https" if ssl_ctx else "http"
    if config.is_production and not ssl_ctx and not config.trust_proxy_headers:
        LOGGER.warning(
            "Ejecutando en producción sin TLS directo. Asegúrate de estar detrás de Caddy/Nginx con HTTPS."
        )
    LOGGER.info("NoteHurts Server iniciando en %s://%s:%d (%s)", scheme, config.host, config.port, config.env)
    app = create_app(config)
    web.run_app(app, host=config.host, port=config.port, ssl_context=ssl_ctx, access_log=None)


if __name__ == "__main__":
    main()
