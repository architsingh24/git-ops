import json
import stat

import pytest
from fastapi.testclient import TestClient

from dashboard import server
from dashboard.auth import AuthError, AuthStore

PW = "correct horse"


@pytest.fixture
def store(tmp_path):
    return AuthStore(tmp_path / "auth.json")


@pytest.fixture
def client(store, monkeypatch):
    monkeypatch.setattr(server, "auth_store", store)
    return TestClient(server.app, base_url="http://127.0.0.1:8501")


# ---------- store ----------

def test_setup_then_login(store):
    assert not store.account_exists()
    store.setup("dev", PW)
    assert store.account_exists()
    assert store.get_session(store.login("dev", PW)).username == "dev"


@pytest.mark.parametrize("user,pw", [("dev", "wrong pass"), ("other", PW), ("", "")])
def test_bad_login(store, user, pw):
    store.setup("dev", PW)
    with pytest.raises(AuthError) as e:
        store.login(user, pw)
    assert e.value.status == 401


def test_setup_rules(store):
    with pytest.raises(AuthError):
        store.setup("dev", "short")
    with pytest.raises(AuthError):
        store.setup("  ", PW)
    store.setup("dev", PW)
    with pytest.raises(AuthError) as e:
        store.setup("dev2", PW)
    assert e.value.status == 409


def test_lockout_after_repeated_failures(store):
    store.setup("dev", PW)
    for _ in range(5):
        with pytest.raises(AuthError):
            store.login("dev", "nope nope")
    with pytest.raises(AuthError) as e:
        store.login("dev", PW)  # right password, but locked out for now
    assert e.value.status == 429


def test_keys_encrypted_at_rest_and_survive_restart(store, tmp_path):
    s = store.get_session(store.setup("dev", PW))
    store.update_keys(s, {"openai": "sk-test-1234567890", "ollama_url": "http://box:11434"})

    raw = (tmp_path / "auth.json").read_text()
    assert "sk-test-1234567890" not in raw and PW not in raw
    assert stat.S_IMODE((tmp_path / "auth.json").stat().st_mode) == 0o600

    fresh = AuthStore(tmp_path / "auth.json")  # simulates relaunching the dashboard
    s2 = fresh.get_session(fresh.login("dev", PW))
    keys = fresh.keys_for_requests(s2)
    assert keys["openai"] == "sk-test-1234567890"
    assert keys["ollama_url"] == "http://box:11434"


def test_describe_never_returns_secret(store):
    s = store.get_session(store.setup("dev", PW))
    desc = store.update_keys(s, {"anthropic": "sk-ant-abcdefgh9999"})
    assert desc["anthropic"] == {"saved": True, "hint": "…9999"}
    assert desc["openai"] == {"saved": False, "hint": None}
    assert "sk-ant-abcdefgh9999" not in json.dumps(desc)


def test_update_semantics(store):
    s = store.get_session(store.setup("dev", PW))
    store.update_keys(s, {"openai": "sk-one-11111111", "groq": "gsk-22222222"})
    store.update_keys(s, {"openai": ""})            # "" removes
    store.update_keys(s, {"gemini": "AIza-33333333"})  # others untouched
    keys = store.keys_for_requests(s)
    assert "openai" not in keys
    assert keys["groq"] == "gsk-22222222" and keys["gemini"] == "AIza-33333333"
    with pytest.raises(AuthError):
        store.update_keys(s, {"bogus": "x"})


def test_logout_ends_session(store):
    token = store.setup("dev", PW)
    store.logout(token)
    assert store.get_session(token) is None


# ---------- HTTP ----------

def test_pages_redirect_until_signed_in(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert client.get("/login").status_code == 200


def test_api_requires_session(client):
    assert client.get("/api/status").status_code == 401
    assert client.post("/api/tools/execute", json={"tool_name": "x"}).status_code == 401
    assert client.get("/api/auth/state").json()["setup_required"] is True


def test_full_flow(client):
    r = client.post("/api/auth/setup", json={"username": "dev", "password": PW})
    assert r.status_code == 200
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie

    assert client.get("/api/tools").status_code == 200
    assert client.get("/", follow_redirects=False).status_code == 200
    assert client.get("/login", follow_redirects=False).status_code == 303

    r = client.put("/api/settings/keys", json={"groq": "gsk-abcdef123456"})
    assert r.json()["keys"]["groq"]["saved"] is True

    client.post("/api/auth/logout")
    assert client.get("/api/settings/keys").status_code == 401

    assert client.post("/api/auth/login", json={"username": "dev", "password": "bad pass"}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "dev", "password": PW}).status_code == 200
    assert client.get("/api/settings/keys").json()["keys"]["groq"]["hint"] == "…3456"


def test_chat_uses_saved_keys(client, monkeypatch):
    client.post("/api/auth/setup", json={"username": "dev", "password": PW})
    client.put("/api/settings/keys", json={"openai": "sk-saved-000000", "groq": "gsk-saved-111111"})
    seen = {}

    async def fake_execute_query(prompt, model, api_keys, history):
        seen.update(api_keys)
        return {"ok": True}

    monkeypatch.setattr(server.ai_engine, "execute_query", fake_execute_query)
    monkeypatch.setattr(server.mcp_manager, "is_running", lambda: True)
    r = client.post("/api/chat", json={"prompt": "hi", "api_keys": {"groq": "gsk-typed-222222", "openai": ""}})
    assert r.status_code == 200
    assert seen["openai"] == "sk-saved-000000"   # blank in request -> saved key used
    assert seen["groq"] == "gsk-typed-222222"    # typed key overrides saved
    assert seen["ollama_url"] == "http://localhost:11434"


def test_cross_site_login_blocked(client):
    r = client.post("/api/auth/login", json={"username": "dev", "password": PW},
                    headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


# ---------- chat history ----------

def test_conversations_encrypted_per_account_and_survive_restart(client, store, tmp_path):
    from dashboard.auth import AuthStore

    client.post("/api/auth/setup", json={"username": "dev", "password": PW})
    assert client.get("/api/conversations").json()["conversations"] == []
    convo = {"id": "c1", "title": "secret project", "createdAt": 1,
             "messages": [{"role": "user", "content": "private repo acme/secret"}]}
    assert client.put("/api/conversations", json={"conversations": [convo]}).json()["saved"] == 1

    raw = (tmp_path / "conversations.enc").read_bytes()
    assert b"acme/secret" not in raw and b"secret project" not in raw

    # Relaunch: new store object, sign in again, history is back.
    fresh = AuthStore(tmp_path / "auth.json")
    server.auth_store = fresh
    client.cookies.clear()
    assert client.get("/api/conversations").status_code == 401
    client.post("/api/auth/login", json={"username": "dev", "password": PW})
    got = client.get("/api/conversations").json()["conversations"]
    assert got[0]["title"] == "secret project"
    assert got[0]["messages"][0]["content"] == "private repo acme/secret"


def test_conversations_trimmed():
    from dashboard.conversations import MAX_TOOL_RESULT_CHARS, _clean

    big = {"ok": True, "data": {"diff_text": "x" * (MAX_TOOL_RESULT_CHARS * 2)}}
    convo = {"id": "c", "messages": [{"role": "assistant", "content": "d",
                                      "tool_calls": [{"name": "get_diff", "result": big}],
                                      "tool_call": {"name": "get_diff", "result": big}}]}
    out = _clean([convo, {"no": "id"}, "junk"])
    assert len(out) == 1
    msg = out[0]["messages"][0]
    assert "tool_call" not in msg
    assert msg["tool_calls"][0]["result"]["truncated"] is True


def test_conversations_need_session(client):
    assert client.put("/api/conversations", json={"conversations": []}).status_code == 401
