"""
Rate limits and usage per model: how much more each model can be used right
now, and when each limit resets.

Where the numbers come from:

- **Anthropic, OpenAI, Groq** send the account's real limits with every reply,
  as HTTP headers (`anthropic-ratelimit-*`, `x-ratelimit-*`). They are read on
  every call (`observe`), so the numbers are the provider's own.
    * Anthropic: requests, input tokens and output tokens per minute; `*-reset`
      is the time (RFC 3339) the bucket is full again.
    * OpenAI: requests and tokens; `*-reset` is a wait ("6m0s").
    * Groq: requests per **day** and tokens per **minute**; `*-reset` is a wait.
- **Gemini** sends no limit headers, and its per-model limits are only shown in
  Google AI Studio. Requests and tokens are counted here; the limits come from
  Gemini's own quota error (a 429 names the quota and its value) or from the
  numbers the user copies from AI Studio. Daily quotas reset at midnight
  Pacific time.
- **Ollama** runs locally: no limits.

Every model call is also logged (time, model, tokens) to
`$DASHBOARD_DATA_DIR/usage_calls.jsonl`, so per-minute, per-day and per-month
counts survive a restart.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Deque, Dict, List, Mapping, Optional, Tuple
from zoneinfo import ZoneInfo

from .chatbot.models import MODEL_CATALOG

PACIFIC = ZoneInfo("America/Los_Angeles")
KEEP_DAYS = 35            # call log kept long enough for "this month"
DEFAULT_CALLS_PER_MESSAGE = 2.0
DEFAULT_TOKENS_PER_CALL = 3_000

SOURCE_NOTE = {
    "anthropic": "Live limits reported by Anthropic with each reply.",
    "openai": "Live limits reported by OpenAI with each reply.",
    "groq": "Live limits reported by Groq with each reply (requests per day, tokens per minute).",
    "gemini": ("Gemini doesn't report its limits, so usage is counted here. Limits come from Gemini's own "
               "quota errors or from the numbers in Google AI Studio (Rate limits page); daily quotas "
               "reset at midnight Pacific time."),
    "ollama": "Runs on your computer: no rate limits or cost.",
}
VENDOR = {"anthropic": "Anthropic", "openai": "OpenAI", "groq": "Groq", "gemini": "Gemini", "ollama": "Ollama"}


def _data_dir() -> Path:
    return Path(os.environ.get("DASHBOARD_DATA_DIR") or Path.home() / ".github_ops_mcp")


# ---------------------------------------------------------------- parsing
_DURATION = re.compile(r"(\d+(?:\.\d+)?)(ms|h|m|s)")


def parse_duration(text: str) -> Optional[float]:
    """Seconds in "6m0s", "2m59.56s", "1s", "120ms", "1h2m" (OpenAI/Groq reset values)."""
    if not text:
        return None
    text = text.strip()
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return float(text)
    parts = _DURATION.findall(text)
    if not parts or "".join(n + u for n, u in parts) != text:
        return None
    scale = {"h": 3600, "m": 60, "s": 1, "ms": 0.001}
    return sum(float(n) * scale[u] for n, u in parts)


def parse_time(text: str) -> Optional[float]:
    """Epoch seconds for an RFC 3339 time ("2026-12-06T07:21:00Z")."""
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.strip().replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _int(v: Any) -> Optional[int]:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


@dataclass
class Meter:
    key: str                  # "requests_minute", "input_tokens_minute", ...
    label: str                # "Requests per minute"
    limit: Optional[int]
    remaining: Optional[int]
    reset_at: Optional[float]  # epoch seconds when it is full again
    source: str               # "reported by Anthropic", "counted here", ...
    observed_at: float
    unit: str = "requests"    # or "tokens"

    def now(self, t: float) -> "Meter":
        """The meter as of time t: a bucket whose reset time has passed is full again."""
        if self.reset_at is not None and t >= self.reset_at and self.limit is not None:
            return Meter(self.key, self.label, self.limit, self.limit, None, self.source, self.observed_at, self.unit)
        return self


def meters_from_headers(provider: str, headers: Mapping[str, str], now: float) -> List[Meter]:
    """The limits a provider reported in one reply's headers."""
    h = {k.lower(): v for k, v in headers.items()}
    out: List[Meter] = []
    if provider == "anthropic":
        src = "reported by Anthropic"
        kinds = [("requests", "Requests per minute", "requests"),
                 ("input-tokens", "Input tokens per minute", "tokens"),
                 ("output-tokens", "Output tokens per minute", "tokens")]
        if not any(f"anthropic-ratelimit-{k}-limit" in h for k, _, _ in kinds[1:]):
            kinds.append(("tokens", "Tokens per minute", "tokens"))
        for kind, label, unit in kinds:
            limit = _int(h.get(f"anthropic-ratelimit-{kind}-limit"))
            if limit is None:
                continue
            out.append(Meter(f"{kind.replace('-', '_')}_minute", label, limit,
                             _int(h.get(f"anthropic-ratelimit-{kind}-remaining")),
                             parse_time(h.get(f"anthropic-ratelimit-{kind}-reset", "")), src, now, unit))
    elif provider in ("openai", "groq"):
        src = f"reported by {VENDOR[provider]}"
        # Groq: requests are per day and tokens per minute. OpenAI doesn't name
        # the window in the header; the reset countdown shows it.
        labels = ({"requests": ("requests_day", "Requests per day"), "tokens": ("tokens_minute", "Tokens per minute")}
                  if provider == "groq" else
                  {"requests": ("requests", "Requests"), "tokens": ("tokens", "Tokens")})
        for kind in ("requests", "tokens"):
            limit = _int(h.get(f"x-ratelimit-limit-{kind}"))
            if limit is None:
                continue
            wait = parse_duration(h.get(f"x-ratelimit-reset-{kind}", ""))
            key, label = labels[kind]
            out.append(Meter(key, label, limit, _int(h.get(f"x-ratelimit-remaining-{kind}")),
                             now + wait if wait is not None else None, src, now, kind))
    return out


def gemini_quota_from_error(body: Any) -> Tuple[Dict[str, int], Optional[float]]:
    """Limits named in a Gemini 429 ({"rpm": 15, "rpd": 1000, ...}) and the retry delay in seconds."""
    limits: Dict[str, int] = {}
    retry = None
    details = (body or {}).get("error", {}).get("details", []) if isinstance(body, dict) else []
    for d in details if isinstance(details, list) else []:
        kind = str(d.get("@type", ""))
        if kind.endswith("QuotaFailure"):
            for v in d.get("violations", []) or []:
                qid = f"{v.get('quotaId', '')} {v.get('quotaMetric', '')}".lower()
                value = _int(v.get("quotaValue"))
                if value is None:
                    continue
                if "token" in qid and "minute" in qid:
                    limits["tpm"] = value
                elif "request" in qid and "day" in qid:
                    limits["rpd"] = value
                elif "request" in qid and "minute" in qid:
                    limits["rpm"] = value
        elif kind.endswith("RetryInfo"):
            retry = parse_duration(str(d.get("retryDelay", "")))
    return limits, retry


def pacific_day_start(now: float) -> float:
    """Start of the current day in Pacific time, when Gemini's daily quotas reset."""
    t = datetime.fromtimestamp(now, PACIFIC)
    return datetime(t.year, t.month, t.day, tzinfo=PACIFIC).timestamp()


def next_pacific_midnight(now: float) -> float:
    t = datetime.fromtimestamp(now, PACIFIC) + timedelta(days=1)
    return datetime(t.year, t.month, t.day, tzinfo=PACIFIC).timestamp()


# ---------------------------------------------------------------- tracker
class RateLimits:
    def __init__(self, data_dir: Optional[Path] = None):
        self._lock = threading.Lock()
        self._dir = data_dir
        self.calls: Dict[str, Deque[Tuple[float, int, int]]] = {}
        self.messages: Dict[str, int] = {}
        self.reported: Dict[str, Dict[str, Meter]] = {}
        self.blocked: Dict[str, Dict[str, Any]] = {}
        self.learned: Dict[str, Dict[str, int]] = {}   # Gemini limits from quota errors
        self.user_limits: Dict[str, Dict[str, int]] = {}
        self._loaded = False

    # -- storage
    @property
    def dir(self) -> Path:
        return self._dir or _data_dir()

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        cutoff = time.time() - KEEP_DAYS * 86400
        log = self.dir / "usage_calls.jsonl"
        kept = []
        if log.exists():
            for line in log.read_text().splitlines():
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("t", 0) >= cutoff and r.get("m"):
                    kept.append(line)
                    if r.get("kind") == "message":
                        self.messages[r["m"]] = self.messages.get(r["m"], 0) + 1
                    else:
                        self.calls.setdefault(r["m"], deque()).append((r["t"], r.get("p", 0), r.get("c", 0)))
            log.write_text("".join(l + "\n" for l in kept))  # drop old lines
        saved = self.dir / "model_limits.json"
        if saved.exists():
            try:
                data = json.loads(saved.read_text())
                self.user_limits = data.get("user", {})
                self.learned = data.get("learned", {})
            except ValueError:
                pass

    def _append(self, record: Dict[str, Any]) -> None:
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            with open(self.dir / "usage_calls.jsonl", "a") as f:
                f.write(json.dumps(record) + "\n")
        except OSError:
            pass  # counting still works in memory

    def _save_limits(self) -> None:
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            (self.dir / "model_limits.json").write_text(
                json.dumps({"user": self.user_limits, "learned": self.learned}, indent=2))
        except OSError:
            pass

    # -- recording
    def count(self, model_id: str, prompt_tokens: int, completion_tokens: int, now: Optional[float] = None) -> None:
        """One model call and its tokens."""
        now = now or time.time()
        with self._lock:
            self._load()
            self.calls.setdefault(model_id, deque()).append((now, prompt_tokens, completion_tokens))
            self._append({"t": now, "m": model_id, "p": prompt_tokens, "c": completion_tokens})

    def note_message(self, model_id: str, now: Optional[float] = None) -> None:
        """One chat message answered (partly) by this model; for "messages left" estimates."""
        now = now or time.time()
        with self._lock:
            self._load()
            self.messages[model_id] = self.messages.get(model_id, 0) + 1
            self._append({"t": now, "m": model_id, "kind": "message"})

    def observe(self, model_id: str, headers: Mapping[str, str], status: int = 200, body: Any = None,
                now: Optional[float] = None) -> None:
        """Read the limits a reply (or error) reported."""
        now = now or time.time()
        provider = MODEL_CATALOG.get(model_id, {}).get("provider")
        if not provider:
            return
        with self._lock:
            self._load()
            meters = meters_from_headers(provider, headers or {}, now)
            if meters:
                self.reported[model_id] = {m.key: m for m in meters}
            if status == 429:
                h = {k.lower(): v for k, v in (headers or {}).items()}
                wait = parse_duration(str(h.get("retry-after", "")))
                reason = "rate limit reached"
                until = now + wait if wait is not None else None
                if provider == "gemini":
                    learned, retry = gemini_quota_from_error(body)
                    if learned:
                        self.learned[model_id] = {**self.learned.get(model_id, {}), **learned}
                        self._save_limits()
                        if "rpd" in learned and retry is None:
                            until = next_pacific_midnight(now)
                    if retry is not None:
                        until = now + retry
                    reason = "Gemini quota reached"
                code = ((body or {}).get("error", {}) if isinstance(body, dict) else {})
                code = (code.get("details") or {}) if isinstance(code, dict) else {}
                if isinstance(code, dict) and code.get("error_code") == "enforced_spend_limit_reached":
                    reason, until = "monthly spend limit reached (raise it in the Anthropic Console)", None
                if until is None and not meters:
                    until = now + 60
                self.blocked[model_id] = {"until": until, "reason": reason, "at": now}
            elif status < 400:
                self.blocked.pop(model_id, None)

    def set_user_limits(self, model_id: str, limits: Dict[str, Optional[int]]) -> None:
        """Limits typed in by the user (Gemini: from AI Studio). None or 0 clears one."""
        with self._lock:
            self._load()
            clean = {k: int(v) for k, v in limits.items() if k in ("rpm", "tpm", "rpd") and v}
            if clean:
                self.user_limits[model_id] = clean
            else:
                self.user_limits.pop(model_id, None)
            self._save_limits()

    def reset(self) -> None:
        with self._lock:
            self.calls.clear()
            self.messages.clear()
            self.reported.clear()
            self.blocked.clear()
            self._loaded = True
            try:
                (self.dir / "usage_calls.jsonl").unlink(missing_ok=True)
            except OSError:
                pass

    # -- reading
    def used_models(self) -> set:
        with self._lock:
            self._load()
            return {m for m, calls in self.calls.items() if calls}

    def _window(self, model_id: str, since: float) -> Tuple[int, int, int, Optional[float]]:
        """(calls, prompt tokens, completion tokens, oldest call time) since `since`."""
        n = p = c = 0
        oldest = None
        for t, pt, ct in self.calls.get(model_id, ()):
            if t >= since:
                n, p, c = n + 1, p + pt, c + ct
                oldest = t if oldest is None else min(oldest, t)
        return n, p, c, oldest

    def _gemini_meters(self, model_id: str, now: float) -> List[Meter]:
        limits = {**self.learned.get(model_id, {}), **self.user_limits.get(model_id, {})}
        src = "your setting" if model_id in self.user_limits else ("from Gemini's quota error" if model_id in self.learned else "counted here")
        n_min, p_min, _, oldest = self._window(model_id, now - 60)
        n_day, _, _, _ = self._window(model_id, pacific_day_start(now))
        minute_reset = (oldest + 60) if oldest else None
        meters = []
        for key, label, used, unit, reset in (
            ("requests_minute", "Requests per minute", n_min, "requests", minute_reset),
            ("input_tokens_minute", "Input tokens per minute", p_min, "tokens", minute_reset),
            ("requests_day", "Requests per day", n_day, "requests", next_pacific_midnight(now)),
        ):
            limit = limits.get({"requests_minute": "rpm", "input_tokens_minute": "tpm", "requests_day": "rpd"}[key])
            if limit is None and key != "requests_day":
                continue  # without a limit, per-minute counts say little
            remaining = max(0, limit - used) if limit is not None else None
            meters.append(Meter(key, label, limit, remaining, reset, src, now, unit))
        return meters

    def snapshot(self, model_ids: List[str], available: Dict[str, bool], now: Optional[float] = None) -> List[Dict[str, Any]]:
        now = now or time.time()
        with self._lock:
            self._load()
            local_midnight = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
            month_start = datetime.fromtimestamp(now).replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()
            out = []
            for model_id in model_ids:
                info = MODEL_CATALOG[model_id]
                provider = info["provider"]
                if provider == "gemini":
                    meters = self._gemini_meters(model_id, now)
                elif provider == "ollama":
                    meters = []
                else:
                    meters = [m.now(now) for m in self.reported.get(model_id, {}).values()]
                n_all, p_all, c_all, _ = self._window(model_id, 0)
                n_day, p_day, c_day, _ = self._window(model_id, local_midnight)
                n_mon, p_mon, c_mon, _ = self._window(model_id, month_start)
                n_min, p_min, c_min, _ = self._window(model_id, now - 60)
                price = lambda p, c: round(p / 1e6 * info["input_per_m"] + c / 1e6 * info["output_per_m"], 6)  # noqa: E731
                left, limited_by = self._messages_left(model_id, meters, n_all, p_all + c_all)
                blocked = self.blocked.get(model_id)
                if blocked and blocked.get("until") and now >= blocked["until"]:
                    blocked = None
                out.append({
                    "id": model_id, "label": info["label"], "provider": provider, "vendor": VENDOR[provider],
                    "tier": info["tier"], "available": available.get(model_id, False),
                    "note": SOURCE_NOTE[provider],
                    "meters": [dict(asdict(m), used=(m.limit - m.remaining) if m.limit is not None and m.remaining is not None else None)
                               for m in meters],
                    "waiting_for_first_reply": provider in ("anthropic", "openai", "groq") and not meters,
                    "messages_left": left, "limited_by": limited_by,
                    "blocked": blocked,
                    "editable_limits": provider == "gemini",
                    "user_limits": self.user_limits.get(model_id, {}),
                    "usage": {
                        "minute": {"calls": n_min, "tokens": p_min + c_min},
                        "today": {"calls": n_day, "tokens": p_day + c_day, "cost_usd": price(p_day, c_day)},
                        "month": {"calls": n_mon, "tokens": p_mon + c_mon, "cost_usd": price(p_mon, c_mon)},
                        "total": {"calls": n_all, "tokens": p_all + c_all, "cost_usd": price(p_all, c_all),
                                  "messages": self.messages.get(model_id, 0)},
                    },
                    "now": now,
                })
            return out

    def _messages_left(self, model_id: str, meters: List[Meter], calls: int, tokens: int) -> Tuple[Optional[int], Optional[str]]:
        """About how many more chat messages fit before the tightest limit, and which limit that is."""
        msgs = self.messages.get(model_id, 0)
        calls_per_msg = calls / msgs if msgs and calls else DEFAULT_CALLS_PER_MESSAGE
        tokens_per_call = tokens / calls if calls else DEFAULT_TOKENS_PER_CALL
        best = None
        for m in meters:
            if m.remaining is None:
                continue
            if m.unit == "requests":
                n = m.remaining / max(calls_per_msg, 1)
            else:
                share = 0.85 if "input" in m.key else (0.15 if "output" in m.key else 1.0)
                n = m.remaining / max(tokens_per_call * share * calls_per_msg, 1)
            if best is None or n < best[0]:
                best = (n, m.label)
        return (int(best[0]), best[1]) if best else (None, None)


rate_limits = RateLimits()
