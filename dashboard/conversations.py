"""
Chat history, stored on the server for the signed-in account.

Conversations are encrypted with the same password-derived key as the saved
API keys (see auth.py), so the file on disk is unreadable without the
password, and the history follows the account to any browser.

The page saves the whole list after each change; this module trims what it
stores so the file stays small (long tool outputs such as big diffs are cut).
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Dict, List

from cryptography.fernet import InvalidToken

MAX_CONVERSATIONS = 100
MAX_MESSAGES_PER_CONVERSATION = 200
MAX_TOOL_RESULT_CHARS = 20_000

_lock = threading.Lock()


def _trim_tool_result(result: Any) -> Any:
    text = json.dumps(result, default=str)
    if len(text) <= MAX_TOOL_RESULT_CHARS:
        return result
    return {"ok": (result or {}).get("ok") if isinstance(result, dict) else None,
            "truncated": True, "preview": text[:MAX_TOOL_RESULT_CHARS]}


def _clean(conversations: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    cleaned = []
    for convo in conversations[:MAX_CONVERSATIONS]:
        if not isinstance(convo, dict) or not convo.get("id"):
            continue
        messages = []
        for m in (convo.get("messages") or [])[-MAX_MESSAGES_PER_CONVERSATION:]:
            if not isinstance(m, dict):
                continue
            m = dict(m)
            if isinstance(m.get("tool_calls"), list):
                m["tool_calls"] = [
                    {**c, "result": _trim_tool_result(c.get("result"))} if isinstance(c, dict) else c
                    for c in m["tool_calls"]
                ]
            m.pop("tool_call", None)  # legacy duplicate of the last tool call
            messages.append(m)
        cleaned.append({
            "id": str(convo["id"])[:100],
            "title": str(convo.get("title") or "")[:200],
            "createdAt": convo.get("createdAt"),
            "messages": messages,
        })
    return cleaned


class ConversationStore:
    def __init__(self, path: Path):
        self.path = path

    def load(self, session) -> List[Dict[str, Any]]:
        try:
            token = self.path.read_bytes()
        except FileNotFoundError:
            return []
        try:
            return json.loads(session.fernet.decrypt(token))
        except (InvalidToken, ValueError):
            return []

    def save(self, session, conversations: List[Dict[str, Any]]) -> int:
        data = _clean(conversations)
        blob = session.fernet.encrypt(json.dumps(data, default=str).encode())
        with _lock:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            tmp = self.path.with_suffix(".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(blob)
            os.replace(tmp, self.path)
        return len(data)


def store_for(auth_store) -> ConversationStore:
    """The conversation file that sits next to the account file."""
    return ConversationStore(auth_store.path.with_name("conversations.enc"))
