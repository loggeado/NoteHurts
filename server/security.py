"""Utilidades criptográficas y validación de credenciales para NoteHurts."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from typing import Any, Dict, Optional

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,189}\.[A-Za-z]{2,24}$")

SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def hash_password(password: str) -> str:
    """Hashea una contraseña usando scrypt con salt aleatorio único."""
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=SCRYPT_DKLEN,
    )
    return (
        f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}$"
        f"{_b64url_encode(salt)}${_b64url_encode(digest)}"
    )


def verify_password(password: str, stored_hash: str) -> bool:
    """Verifica contraseña en tiempo constante."""
    try:
        scheme, n_s, r_s, p_s, salt_b64, hash_b64 = stored_hash.split("$")
        if scheme != "scrypt":
            return False
        n, r, p = int(n_s), int(r_s), int(p_s)
        salt = _b64url_decode(salt_b64)
        expected = _b64url_decode(hash_b64)
        candidate = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=n,
            r=r,
            p=p,
            dklen=len(expected),
        )
        return hmac.compare_digest(candidate, expected)
    except Exception:
        return False


def validate_username(username: str) -> str:
    cleaned = (username or "").strip()
    if not USERNAME_RE.match(cleaned):
        raise ValueError(
            "El usuario debe tener entre 3 y 32 caracteres (letras, números, '.', '_' o '-')."
        )
    return cleaned


def validate_email(email: str) -> str:
    cleaned = (email or "").strip().lower()
    if not cleaned or len(cleaned) > 254 or not EMAIL_RE.match(cleaned):
        raise ValueError("El correo electrónico no es válido.")
    return cleaned


def validate_password(password: str) -> str:
    if not isinstance(password, str) or len(password) < 8:
        raise ValueError("La contraseña debe tener al menos 8 caracteres.")
    if len(password) > 128:
        raise ValueError("La contraseña no puede superar los 128 caracteres.")
    return password


def create_access_token(user_id: str, username: str, secret_key: str, ttl_seconds: int) -> str:
    """Genera un JWT HS256 compacto sin dependencias externas."""
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": user_id,
        "usr": username,
        "typ": "access",
        "iat": now,
        "exp": now + int(ttl_seconds),
        "jti": secrets.token_urlsafe(12),
    }
    h_enc = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_enc = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_enc}.{p_enc}".encode("ascii")
    sig = hmac.new(secret_key.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{h_enc}.{p_enc}.{_b64url_encode(sig)}"


def verify_access_token(token: str, secret_key: str) -> Optional[Dict[str, Any]]:
    """Valida firma, tipo y expiración del JWT HS256."""
    if not token or not isinstance(token, str):
        return None
    parts = token.split(".")
    if len(parts) != 3:
        return None
    h_enc, p_enc, s_enc = parts
    signing_input = f"{h_enc}.{p_enc}".encode("ascii")
    expected_sig = hmac.new(secret_key.encode("utf-8"), signing_input, hashlib.sha256).digest()
    try:
        actual_sig = _b64url_decode(s_enc)
    except Exception:
        return None
    if not hmac.compare_digest(actual_sig, expected_sig):
        return None
    try:
        header = json.loads(_b64url_decode(h_enc).decode("utf-8"))
        if header.get("alg") != "HS256":
            return None
        payload = json.loads(_b64url_decode(p_enc).decode("utf-8"))
    except Exception:
        return None
    if payload.get("typ") != "access":
        return None
    if int(payload.get("exp") or 0) <= int(time.time()):
        return None
    if not payload.get("sub"):
        return None
    return payload


def generate_refresh_token() -> str:
    """Token opaco de 256 bits para renovación de sesión."""
    return secrets.token_urlsafe(40)


def hash_token(token: str) -> str:
    """Almacena únicamente SHA-256 de tokens de sesión en base de datos."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
