"""
Local login and encrypted API-key vault for the dashboard.

- One local account, created on first launch. The password is stored only as a
  salted scrypt hash.
- Saved API keys are encrypted (Fernet / AES) with a key derived from the
  password, so the file on disk is useless without the password. Keys are
  decrypted at login and held in memory for that session only.
- Sessions are random tokens in an HttpOnly, SameSite=Strict cookie and live
  in memory, so restarting the dashboard means signing in again (one password
  instead of re-entering every API key).

Data lives in $DASHBOARD_DATA_DIR (default ~/.github_ops_mcp/dashboard_auth.json).
Forgot the password? Delete that file: you'll create a new account and
re-enter your keys once.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Optional

from cryptography.fernet import Fernet, InvalidToken

SESSION_COOKIE = "gho_session"
SESSION_TTL_SECONDS = 12 * 60 * 60
MIN_PASSWORD_LEN = 8
MAX_FAILED_LOGINS = 5
LOCKOUT_SECONDS = 30

# Providers whose secrets go in the encrypted vault, plus plain settings.
SECRET_KEYS = ("openai", "gemini", "anthropic", "groq")
PLAIN_SETTINGS = ("ollama_url",)
DEFAULT_OLLAMA_URL = "http://localhost:11434"

_SCRYPT = dict(n=2**14, r=8, p=1, dklen=32)


def _data_file() -> Path:
    root = Path(os.environ.get("DASHBOARD_DATA_DIR") or Path.home() / ".github_ops_mcp")
    return root / "dashboard_auth.json"


def _scrypt(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, maxmem=64 * 1024 * 1024, **_SCRYPT)


def _hint(secret: str) -> str:
    return f"…{secret[-4:]}" if len(secret) >= 8 else "saved"


class AuthError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@dataclass
class Session:
    username: str
    fernet: Fernet
    secrets: Dict[str, str]
    expires_at: float = field(default_factory=lambda: time.time() + SESSION_TTL_SECONDS)


class AuthStore:
    def __init__(self, path: Optional[Path] = None):
        self.path = path or _data_file()
        self._lock = threading.Lock()
        self._sessions: Dict[str, Session] = {}
        self._failed = 0
        self._locked_until = 0.0

    # ---------- persistence ----------
    def _read(self) -> Optional[dict]:
        try:
            return json.loads(self.path.read_text())
        except FileNotFoundError:
            return None

    def _write(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, self.path)

    def account_exists(self) -> bool:
        return self._read() is not None

    # ---------- account ----------
    def setup(self, username: str, password: str) -> str:
        username = (username or "").strip()
        if not username or len(username) > 64:
            raise AuthError("Choose a username (up to 64 characters).")
        if len(password or "") < MIN_PASSWORD_LEN:
            raise AuthError(f"Password must be at least {MIN_PASSWORD_LEN} characters.")
        with self._lock:
            if self.account_exists():
                raise AuthError("An account already exists. Sign in instead.", 409)
            pw_salt, kdf_salt = secrets.token_bytes(16), secrets.token_bytes(16)
            fernet = self._fernet(password, kdf_salt)
            data = {
                "version": 1,
                "username": username,
                "pw_salt": pw_salt.hex(),
                "pw_hash": _scrypt(password, pw_salt).hex(),
                "kdf_salt": kdf_salt.hex(),
                "vault": fernet.encrypt(b"{}").decode(),
                "settings": {"ollama_url": DEFAULT_OLLAMA_URL},
            }
            self._write(data)
            return self._new_session(username, fernet, {})

    def login(self, username: str, password: str) -> str:
        with self._lock:
            now = time.time()
            if now < self._locked_until:
                raise AuthError(f"Too many attempts. Try again in {int(self._locked_until - now) + 1}s.", 429)
            data = self._read()
            if data is None:
                raise AuthError("No account yet. Create one first.", 409)
            pw_ok = hmac.compare_digest(
                _scrypt(password or "", bytes.fromhex(data["pw_salt"])).hex(), data["pw_hash"]
            )
            if not (pw_ok and hmac.compare_digest((username or "").strip(), data["username"])):
                self._failed += 1
                if self._failed >= MAX_FAILED_LOGINS:
                    self._failed = 0
                    self._locked_until = now + LOCKOUT_SECONDS
                raise AuthError("Incorrect username or password.", 401)
            self._failed = 0
            fernet = self._fernet(password, bytes.fromhex(data["kdf_salt"]))
            try:
                vault = json.loads(fernet.decrypt(data["vault"].encode()))
            except InvalidToken:
                raise AuthError("Saved keys could not be decrypted.", 500)
            return self._new_session(data["username"], fernet, vault)

    def logout(self, token: Optional[str]) -> None:
        if token:
            self._sessions.pop(token, None)

    # ---------- sessions ----------
    @staticmethod
    def _fernet(password: str, salt: bytes) -> Fernet:
        return Fernet(base64.urlsafe_b64encode(_scrypt(password, salt)))

    def _new_session(self, username: str, fernet: Fernet, vault: Dict[str, str]) -> str:
        token = secrets.token_urlsafe(32)
        self._sessions[token] = Session(username, fernet, dict(vault))
        return token

    def get_session(self, token: Optional[str]) -> Optional[Session]:
        if not token:
            return None
        s = self._sessions.get(token)
        if s and s.expires_at < time.time():
            self._sessions.pop(token, None)
            return None
        return s

    # ---------- keys ----------
    def describe_keys(self, session: Session) -> dict:
        """Which keys are saved, without revealing them."""
        data = self._read() or {}
        out = {k: {"saved": bool(session.secrets.get(k)), "hint": _hint(session.secrets[k]) if session.secrets.get(k) else None}
               for k in SECRET_KEYS}
        out["ollama_url"] = (data.get("settings") or {}).get("ollama_url") or DEFAULT_OLLAMA_URL
        return out

    def update_keys(self, session: Session, changes: Dict[str, Optional[str]]) -> dict:
        """Non-empty string sets a key, "" or None removes it, missing keys are left alone."""
        unknown = set(changes) - set(SECRET_KEYS) - set(PLAIN_SETTINGS)
        if unknown:
            raise AuthError(f"Unknown setting(s): {', '.join(sorted(unknown))}")
        with self._lock:
            data = self._read()
            if data is None:
                raise AuthError("No account.", 409)
            for k in SECRET_KEYS:
                if k in changes:
                    value = (changes[k] or "").strip()
                    if value:
                        session.secrets[k] = value
                    else:
                        session.secrets.pop(k, None)
            if "ollama_url" in changes:
                data.setdefault("settings", {})["ollama_url"] = (changes["ollama_url"] or "").strip() or DEFAULT_OLLAMA_URL
            data["vault"] = session.fernet.encrypt(json.dumps(session.secrets).encode()).decode()
            self._write(data)
            # Keep other open sessions of the same user in sync.
            for other in self._sessions.values():
                if other is not session and other.username == session.username:
                    other.secrets = dict(session.secrets)
        return self.describe_keys(session)

    def keys_for_requests(self, session: Session) -> Dict[str, str]:
        data = self._read() or {}
        keys = dict(session.secrets)
        keys["ollama_url"] = (data.get("settings") or {}).get("ollama_url") or DEFAULT_OLLAMA_URL
        return keys


auth_store = AuthStore()
