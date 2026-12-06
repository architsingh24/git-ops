"""Model rate limits: reading provider headers, counting usage, reset times."""
from datetime import datetime

import pytest

from dashboard.limits import (PACIFIC, RateLimits, gemini_quota_from_error, meters_from_headers,
                              next_pacific_midnight, pacific_day_start, parse_duration, parse_time)

NOW = datetime(2026, 12, 6, 10, 0, 0, tzinfo=PACIFIC).timestamp()


@pytest.fixture
def rl(tmp_path):
    return RateLimits(tmp_path)


@pytest.mark.parametrize("text,seconds", [
    ("6m0s", 360), ("2m59.56s", 179.56), ("1s", 1), ("7.66s", 7.66), ("120ms", 0.12), ("1h2m", 3720),
    ("56", 56), ("", None), ("soon", None),
])
def test_parse_duration(text, seconds):
    assert parse_duration(text) == (pytest.approx(seconds) if seconds is not None else None)


def test_parse_time():
    assert parse_time("2026-12-06T18:00:30Z") == datetime(2026, 12, 6, 10, 0, 30, tzinfo=PACIFIC).timestamp()


def test_anthropic_headers():
    h = {"anthropic-ratelimit-requests-limit": "50", "anthropic-ratelimit-requests-remaining": "49",
         "anthropic-ratelimit-requests-reset": "2026-12-06T18:00:01Z",
         "anthropic-ratelimit-input-tokens-limit": "30000", "anthropic-ratelimit-input-tokens-remaining": "27000",
         "anthropic-ratelimit-input-tokens-reset": "2026-12-06T18:00:06Z",
         "anthropic-ratelimit-output-tokens-limit": "8000", "anthropic-ratelimit-output-tokens-remaining": "8000",
         "anthropic-ratelimit-output-tokens-reset": "2026-12-06T18:00:00Z",
         "anthropic-ratelimit-tokens-limit": "8000"}
    m = {x.key: x for x in meters_from_headers("anthropic", h, NOW)}
    assert set(m) == {"requests_minute", "input_tokens_minute", "output_tokens_minute"}
    assert (m["requests_minute"].limit, m["requests_minute"].remaining) == (50, 49)
    assert m["input_tokens_minute"].reset_at == NOW + 6


def test_groq_headers_are_per_day_and_per_minute():
    h = {"x-ratelimit-limit-requests": "1000", "x-ratelimit-remaining-requests": "990",
         "x-ratelimit-reset-requests": "2m59.56s", "x-ratelimit-limit-tokens": "8000",
         "x-ratelimit-remaining-tokens": "7500", "x-ratelimit-reset-tokens": "7.66s"}
    m = {x.key: x for x in meters_from_headers("groq", h, NOW)}
    assert m["requests_day"].label == "Requests per day" and m["requests_day"].remaining == 990
    assert m["tokens_minute"].reset_at == pytest.approx(NOW + 7.66)


def test_openai_headers():
    h = {"X-RateLimit-Limit-Requests": "60", "X-RateLimit-Remaining-Requests": "59", "X-RateLimit-Reset-Requests": "1s"}
    (m,) = meters_from_headers("openai", h, NOW)
    assert (m.limit, m.remaining, m.reset_at) == (60, 59, NOW + 1)


def test_bucket_is_full_again_after_its_reset_time(rl):
    rl.observe("gpt-4o", {"x-ratelimit-limit-requests": "60", "x-ratelimit-remaining-requests": "0",
                          "x-ratelimit-reset-requests": "30s"}, now=NOW)
    before = rl.snapshot(["gpt-4o"], {}, now=NOW + 10)[0]["meters"][0]
    after = rl.snapshot(["gpt-4o"], {}, now=NOW + 31)[0]["meters"][0]
    assert before["remaining"] == 0 and before["reset_at"] == NOW + 30
    assert after["remaining"] == 60


def test_gemini_quota_error_teaches_the_limit(rl):
    body = {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "details": [
        {"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [
            {"quotaMetric": "generativelanguage.googleapis.com/generate_content_free_tier_requests",
             "quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier", "quotaValue": "250"}]},
        {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "37s"}]}}
    assert gemini_quota_from_error(body) == ({"rpd": 250}, 37)
    rl.observe("gemini-3.8-flash", {}, 429, body, now=NOW)
    snap = rl.snapshot(["gemini-3.8-flash"], {}, now=NOW + 1)[0]
    day = next(m for m in snap["meters"] if m["key"] == "requests_day")
    assert day["limit"] == 250 and day["source"] == "from Gemini's quota error"
    assert snap["blocked"]["until"] == NOW + 37


def test_gemini_counts_against_user_limits_and_resets_at_pacific_midnight(rl):
    rl.set_user_limits("gemini-3.5-flash-lite", {"rpm": 15, "tpm": 250000, "rpd": 1000})
    for i in range(3):
        rl.count("gemini-3.5-flash-lite", 2000, 300, now=NOW - 30 + i)
    rl.count("gemini-3.5-flash-lite", 2000, 300, now=pacific_day_start(NOW) - 60)  # yesterday
    snap = rl.snapshot(["gemini-3.5-flash-lite"], {"gemini-3.5-flash-lite": True}, now=NOW)[0]
    m = {x["key"]: x for x in snap["meters"]}
    assert (m["requests_minute"]["remaining"], m["requests_day"]["remaining"]) == (12, 997)
    assert m["input_tokens_minute"]["used"] == 6000
    assert m["requests_day"]["reset_at"] == next_pacific_midnight(NOW)
    assert datetime.fromtimestamp(m["requests_day"]["reset_at"], PACIFIC).hour == 0
    assert snap["messages_left"] is not None


def test_retry_after_blocks_until_then(rl):
    rl.observe("gpt-6-luna", {"retry-after": "20"}, 429, now=NOW)
    assert rl.snapshot(["gpt-6-luna"], {}, now=NOW + 5)[0]["blocked"]["until"] == NOW + 20
    assert rl.snapshot(["gpt-6-luna"], {}, now=NOW + 21)[0]["blocked"] is None


def test_messages_left_uses_the_tightest_limit(rl):
    for _ in range(4):
        rl.count("claude-haiku-5-5", 3000, 400, now=NOW)
    rl.note_message("claude-haiku-5-5", now=NOW)
    rl.note_message("claude-haiku-5-5", now=NOW)  # 2 calls per message
    rl.observe("claude-haiku-5-5", {"anthropic-ratelimit-requests-limit": "50", "anthropic-ratelimit-requests-remaining": "10",
                                    "anthropic-ratelimit-input-tokens-limit": "50000",
                                    "anthropic-ratelimit-input-tokens-remaining": "40000"}, now=NOW)
    snap = rl.snapshot(["claude-haiku-5-5"], {}, now=NOW)[0]
    assert (snap["messages_left"], snap["limited_by"]) == (5, "Requests per minute")


def test_usage_survives_a_restart(tmp_path):
    a = RateLimits(tmp_path)
    a.count("gpt-4o", 1000, 100, now=NOW)
    a.set_user_limits("gemini-3.8-flash", {"rpd": 100})
    b = RateLimits(tmp_path)
    snap = b.snapshot(["gpt-4o", "gemini-3.8-flash"], {}, now=NOW + 5)
    assert snap[0]["usage"]["total"]["calls"] == 1 and snap[0]["usage"]["total"]["tokens"] == 1100
    assert snap[1]["user_limits"] == {"rpd": 100}


def test_ollama_has_no_limits(rl):
    snap = rl.snapshot(["ollama"], {"ollama": True}, now=NOW)[0]
    assert snap["meters"] == [] and "no rate limits" in snap["note"]


def test_limits_endpoint(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from dashboard import server
    from dashboard.auth import SESSION_COOKIE

    fresh = RateLimits(tmp_path)
    monkeypatch.setattr(server, "rate_limits", fresh)
    monkeypatch.setattr(server.auth_store, "get_session", lambda token: object())
    monkeypatch.setattr(server.auth_store, "keys_for_requests", lambda s: {"gemini": "k"})
    client = TestClient(server.app, base_url="http://127.0.0.1:8501")
    client.cookies.set(SESSION_COOKIE, "x")
    ids = [m["id"] for m in client.get("/api/limits").json()["models"]]
    assert ids == ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
    assert client.put("/api/limits/gemini-3.8-flash", json={"rpd": 500}).json()["ok"]
    assert fresh.user_limits["gemini-3.8-flash"] == {"rpd": 500}
    assert client.put("/api/limits/claude-opus-5-5", json={"rpd": 5}).status_code == 400
