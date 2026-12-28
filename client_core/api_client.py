"""Cliente HTTPS sin dependencias externas (urllib) para NoteHurts."""

from __future__ import annotations

import json
import platform
import ssl
from typing import Any, Callable, Dict, List, Optional
import urllib.error
import urllib.parse
import urllib.request


class ApiError(Exception):
    """Error controlado del servidor o de conexión."""

    def __init__(self, message: str, status: int = 0, code: str = "network_error") -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


def normalize_server_url(url: str) -> str:
    clean = (url or "").strip().rstrip("/")
    if not clean:
        raise ApiError("Ingresa la dirección del servidor.", code="invalid_url")
    if not (clean.startswith("https://") or clean.startswith("http://")):
        clean = "https://" + clean
    parsed = urllib.parse.urlparse(clean)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ApiError("URL del servidor inválida.", code="invalid_url")
    return clean


def is_insecure_remote_url(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    return parsed.scheme == "http" and host not in ("127.0.0.1", "localhost", "::1")


class NoteHurtsApiClient:
    """Cliente REST con renovación automática de access_token."""

    def __init__(
        self,
        base_url: str,
        access_token: str = "",
        refresh_token: str = "",
        on_tokens_updated: Optional[Callable[[Dict[str, Any]], None]] = None,
        timeout: float = 15.0,
    ) -> None:
        self.base_url = normalize_server_url(base_url) if base_url else ""
        self.access_token = access_token
        self.refresh_token = refresh_token
        self.on_tokens_updated = on_tokens_updated
        self.timeout = timeout
        self._ssl_ctx = ssl.create_default_context()

    def _device_name(self) -> str:
        return f"NoteHurts-{platform.system()}-{platform.machine()}"[:80]

    def _raw_request(
        self,
        method: str,
        path: str,
        body: Optional[Dict[str, Any]] = None,
        use_auth: bool = False,
    ) -> Dict[str, Any]:
        if not self.base_url:
            raise ApiError("No hay servidor configurado.", code="no_server")
        url = f"{self.base_url}{path}"
        headers = {"Accept": "application/json", "User-Agent": "NoteHurts-Client/1.0"}
        data_bytes = None
        if body is not None:
            data_bytes = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        if use_auth and self.access_token:
            headers["Authorization"] = f"Bearer {self.access_token}"

        req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method)
        try:
            with urllib.request.urlopen(
                req,
                timeout=self.timeout,
                context=self._ssl_ctx if url.startswith("https://") else None,
            ) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            raw_err = exc.read().decode("utf-8", errors="replace")
            msg = f"Error del servidor ({exc.code})."
            code = "http_error"
            try:
                parsed = json.loads(raw_err)
                msg = parsed.get("message") or msg
                code = parsed.get("error") or code
            except json.JSONDecodeError:
                pass
            raise ApiError(msg, status=exc.code, code=code) from exc
        except urllib.error.URLError as exc:
            raise ApiError(f"Sin conexión con el servidor: {exc.reason}", code="offline") from exc
        except TimeoutError as exc:
            raise ApiError("El servidor tardó demasiado en responder.", code="timeout") from exc
        except Exception as exc:
            raise ApiError(f"Error de red: {exc}", code="network_error") from exc

    def _authed_request(
        self, method: str, path: str, body: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        try:
            return self._raw_request(method, path, body=body, use_auth=True)
        except ApiError as exc:
            if exc.status == 401 and self.refresh_token:
                self.refresh()
                return self._raw_request(method, path, body=body, use_auth=True)
            raise

    def health(self) -> Dict[str, Any]:
        return self._raw_request("GET", "/api/health")

    def register(self, username: str, email: str, password: str, display_name: str = "") -> Dict[str, Any]:
        res = self._raw_request(
            "POST",
            "/api/auth/register",
            {
                "username": username,
                "email": email,
                "password": password,
                "display_name": display_name or username,
                "device_name": self._device_name(),
            },
        )
        self._store_tokens(res)
        return res

    def login(self, identifier: str, password: str) -> Dict[str, Any]:
        res = self._raw_request(
            "POST",
            "/api/auth/login",
            {
                "identifier": identifier,
                "password": password,
                "device_name": self._device_name(),
            },
        )
        self._store_tokens(res)
        return res

    def refresh(self) -> Dict[str, Any]:
        if not self.refresh_token:
            raise ApiError("Sesión expirada. Vuelve a iniciar sesión.", status=401, code="no_refresh")
        res = self._raw_request("POST", "/api/auth/refresh", {"refresh_token": self.refresh_token})
        self._store_tokens(res)
        return res

    def logout(self, all_devices: bool = False) -> None:
        try:
            if all_devices:
                self._authed_request("POST", "/api/auth/logout", {"all_devices": True})
            elif self.refresh_token:
                self._raw_request("POST", "/api/auth/logout", {"refresh_token": self.refresh_token})
        except ApiError:
            pass
        self.access_token = ""
        self.refresh_token = ""

    def me(self) -> Dict[str, Any]:
        return self._authed_request("GET", "/api/auth/me")

    def change_password(self, current_password: str, new_password: str) -> Dict[str, Any]:
        res = self._authed_request(
            "POST",
            "/api/auth/change-password",
            {"current_password": current_password, "new_password": new_password},
        )
        self._store_tokens(res)
        return res

    def sync(self, last_version: int, notes: List[Dict[str, Any]]) -> Dict[str, Any]:
        return self._authed_request(
            "POST",
            "/api/sync",
            {"last_version": int(last_version), "notes": notes},
        )

    def _store_tokens(self, payload: Dict[str, Any]) -> None:
        self.access_token = payload.get("access_token", "")
        self.refresh_token = payload.get("refresh_token", "")
        if self.on_tokens_updated:
            self.on_tokens_updated(payload)
