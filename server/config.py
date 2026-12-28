"""Configuración del servidor basada en variables de entorno."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import secrets


@dataclass(frozen=True)
class ServerConfig:
    env: str
    host: str
    port: int
    db_path: str
    secret_key: str
    access_token_ttl_seconds: int
    refresh_token_ttl_seconds: int
    max_body_bytes: int
    cors_origins: tuple[str, ...]
    trust_proxy_headers: bool
    auth_rate_limit: int
    auth_rate_window_seconds: int
    api_rate_limit: int
    api_rate_window_seconds: int
    ssl_cert_path: str
    ssl_key_path: str
    log_level: str

    @property
    def is_production(self) -> bool:
        return self.env.lower() == "production"


def _load_or_create_dev_secret(db_path: str) -> str:
    """En desarrollo, persiste una clave aleatoria local junto a la BD."""
    env_key = os.getenv("NOTEHURTS_SECRET_KEY", "").strip()
    if env_key:
        if len(env_key) < 32:
            raise ValueError("NOTEHURTS_SECRET_KEY debe tener al menos 32 caracteres")
        return env_key
    key_file = Path(db_path).resolve().parent / ".notehurts_secret"
    key_file.parent.mkdir(parents=True, exist_ok=True)
    if key_file.exists():
        saved = key_file.read_text(encoding="utf-8").strip()
        if len(saved) >= 32:
            return saved
    generated = secrets.token_urlsafe(48)
    key_file.write_text(generated, encoding="utf-8")
    try:
        os.chmod(key_file, 0o600)
    except OSError:
        pass
    return generated


def load_config() -> ServerConfig:
    env = os.getenv("NOTEHURTS_ENV", "development").strip().lower()
    db_path = os.getenv("NOTEHURTS_DB_PATH", str(Path(__file__).resolve().parent / "data" / "notehurts.db"))
    secret_env = os.getenv("NOTEHURTS_SECRET_KEY", "").strip()

    if env == "production":
        if len(secret_env) < 32:
            raise RuntimeError(
                "En producción (NOTEHURTS_ENV=production) es obligatorio definir "
                "NOTEHURTS_SECRET_KEY con al menos 32 caracteres aleatorios."
            )
        secret_key = secret_env
    else:
        secret_key = _load_or_create_dev_secret(db_path)

    cors_raw = os.getenv("NOTEHURTS_CORS_ORIGINS", "").strip()
    cors_origins = tuple(o.strip() for o in cors_raw.split(",") if o.strip())

    return ServerConfig(
        env=env,
        host=os.getenv("NOTEHURTS_HOST", "0.0.0.0").strip(),
        port=int(os.getenv("NOTEHURTS_PORT", "8443")),
        db_path=db_path,
        secret_key=secret_key,
        access_token_ttl_seconds=int(os.getenv("NOTEHURTS_ACCESS_TTL", "1800")),        # 30 min
        refresh_token_ttl_seconds=int(os.getenv("NOTEHURTS_REFRESH_TTL", "2592000")),    # 30 días
        max_body_bytes=int(os.getenv("NOTEHURTS_MAX_BODY_BYTES", str(5 * 1024 * 1024))), # 5 MB
        cors_origins=cors_origins,
        trust_proxy_headers=os.getenv("NOTEHURTS_TRUST_PROXY", "0").strip() in ("1", "true", "yes"),
        auth_rate_limit=int(os.getenv("NOTEHURTS_AUTH_RATE_LIMIT", "15")),
        auth_rate_window_seconds=int(os.getenv("NOTEHURTS_AUTH_RATE_WINDOW", "60")),
        api_rate_limit=int(os.getenv("NOTEHURTS_API_RATE_LIMIT", "180")),
        api_rate_window_seconds=int(os.getenv("NOTEHURTS_API_RATE_WINDOW", "60")),
        ssl_cert_path=os.getenv("NOTEHURTS_SSL_CERT", "").strip(),
        ssl_key_path=os.getenv("NOTEHURTS_SSL_KEY", "").strip(),
        log_level=os.getenv("NOTEHURTS_LOG_LEVEL", "INFO").strip().upper(),
    )
