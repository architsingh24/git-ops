"""
GitHub Ops MCP Dashboard Backend (FastAPI).
Connects the Web UI, MCP Server Lifecycle, AI Orchestrator, and Token Analytics.
"""

import asyncio
import json
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .auth import SESSION_COOKIE, SESSION_TTL_SECONDS, AuthError, auth_store
from .chatbot.engine import ai_engine
from .conversations import store_for as conversation_store
from .chatbot.models import MODEL_CATALOG, SMART_AGENT, SMART_AGENT_INFO, is_available
from .mcp_tools.registry import TOOL_REGISTRY
from .mcp_tools.runner import mcp_manager
from .limits import rate_limits
from .usage import token_tracker

app = FastAPI(title="GitHub Ops MCP Dashboard", version="1.0.0")

# The dashboard runs tools with the user's own `gh` login, so only the
# dashboard page itself may call the API. Override via DASHBOARD_ALLOWED_ORIGINS
# (comma-separated) if you serve it from another local port.
DASHBOARD_PORT = int(os.environ.get("DASHBOARD_PORT", "8501"))
ALLOWED_ORIGINS = {
    o.strip()
    for o in os.environ.get(
        "DASHBOARD_ALLOWED_ORIGINS",
        f"http://127.0.0.1:{DASHBOARD_PORT},http://localhost:{DASHBOARD_PORT}",
    ).split(",")
    if o.strip()
}
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]"}


@app.middleware("http")
async def local_only_guard(request: Request, call_next):
    """Block cross-site requests and DNS-rebinding against the local API."""
    if request.url.path.startswith("/api/"):
        host = (request.headers.get("host") or "").rsplit(":", 1)[0].lower()
        if host not in ALLOWED_HOSTS:
            return JSONResponse({"ok": False, "error": "forbidden host"}, status_code=403)
        origin = request.headers.get("origin")
        if origin and origin not in ALLOWED_ORIGINS:
            return JSONResponse({"ok": False, "error": "forbidden origin"}, status_code=403)
        if not request.url.path.startswith("/api/auth/"):
            session = auth_store.get_session(request.cookies.get(SESSION_COOKIE))
            if session is None:
                return JSONResponse({"ok": False, "error": "not signed in"}, status_code=401)
            request.state.session = session
    return await call_next(request)


app.add_middleware(
    CORSMiddleware,
    allow_origins=sorted(ALLOWED_ORIGINS),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT"],
    allow_headers=["Content-Type"],
)

STATIC_DIR = Path(__file__).resolve().parent / "static"


# Request / Response Schemas
class ChatMessage(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    prompt: str
    model: str = "auto"
    api_keys: Optional[Dict[str, str]] = None
    history: List[ChatMessage] = []


class MCPActionRequest(BaseModel):
    action: str  # "start", "stop", "restart"


class Credentials(BaseModel):
    username: str
    password: str


class KeysUpdate(BaseModel):
    openai: Optional[str] = None
    gemini: Optional[str] = None
    anthropic: Optional[str] = None
    groq: Optional[str] = None
    ollama_url: Optional[str] = None


def _signed_in(token: str) -> JSONResponse:
    resp = JSONResponse({"ok": True})
    resp.set_cookie(
        SESSION_COOKIE, token, max_age=SESSION_TTL_SECONDS,
        httponly=True, samesite="strict", path="/",
    )
    return resp


def _auth_error(e: AuthError) -> JSONResponse:
    return JSONResponse({"ok": False, "error": str(e)}, status_code=e.status)


class DirectToolRequest(BaseModel):
    tool_name: str
    arguments: Dict[str, Any] = {}


# --- Lifecycle Events ---
# The standalone MCP server (for desktop AI clients) is NOT started
# automatically: the chat runs tools in-process and never needs it. Start it
# from Settings when a client should connect.
@app.on_event("startup")
async def startup_event():
    # The MiniLM half of the intent model loads in the background; until it is
    # ready the TF-IDF half answers alone (dashboard/chatbot/intent.py).
    from .chatbot import intent
    intent.start_embeddings()


@app.on_event("shutdown")
async def shutdown_event():
    mcp_manager.stop()


# --- Auth & saved keys ---
@app.get("/api/auth/state")
async def auth_state(request: Request):
    session = auth_store.get_session(request.cookies.get(SESSION_COOKIE))
    return {
        "ok": True,
        "setup_required": not auth_store.account_exists(),
        "authenticated": session is not None,
        "username": session.username if session else None,
    }


@app.post("/api/auth/setup")
async def auth_setup(req: Credentials):
    try:
        return _signed_in(auth_store.setup(req.username, req.password))
    except AuthError as e:
        return _auth_error(e)


@app.post("/api/auth/login")
async def auth_login(req: Credentials):
    try:
        return _signed_in(auth_store.login(req.username, req.password))
    except AuthError as e:
        return _auth_error(e)


@app.post("/api/auth/logout")
async def auth_logout(request: Request):
    auth_store.logout(request.cookies.get(SESSION_COOKIE))
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(SESSION_COOKIE, path="/")
    return resp


MAX_CONVERSATIONS_BODY = 5 * 1024 * 1024


class ConversationsUpdate(BaseModel):
    conversations: List[Dict[str, Any]]


@app.get("/api/conversations")
async def get_conversations(request: Request):
    """This account's chat history (decrypted with the signed-in session)."""
    return {"ok": True, "conversations": conversation_store(auth_store).load(request.state.session)}


@app.put("/api/conversations")
async def put_conversations(req: ConversationsUpdate, request: Request):
    """Replace this account's chat history with the list the page sends."""
    if int(request.headers.get("content-length") or 0) > MAX_CONVERSATIONS_BODY:
        raise HTTPException(status_code=413, detail="Chat history too large")
    saved = conversation_store(auth_store).save(request.state.session, req.conversations)
    return {"ok": True, "saved": saved}


@app.get("/api/settings/keys")
async def get_saved_keys(request: Request):
    return {"ok": True, "keys": auth_store.describe_keys(request.state.session)}


@app.put("/api/settings/keys")
async def update_saved_keys(req: KeysUpdate, request: Request):
    try:
        keys = auth_store.update_keys(request.state.session, req.model_dump(exclude_unset=True))
    except AuthError as e:
        return _auth_error(e)
    return {"ok": True, "keys": keys}


# --- API Endpoints ---
@app.get("/api/status")
async def get_status():
    """Returns real-time status of MCP server, active tools, and workspace."""
    status = mcp_manager.get_status()
    tokens = token_tracker.get_summary()
    return {
        "ok": True,
        "mcp_server": status,
        "tokens": tokens,
    }


@app.post("/api/mcp/action")
async def control_mcp_server(req: MCPActionRequest):
    """Controls the background MCP server process (start, stop, restart)."""
    action = req.action.lower()
    if action == "start":
        res = mcp_manager.start()
    elif action == "stop":
        res = mcp_manager.stop()
    elif action == "restart":
        res = mcp_manager.restart()
    else:
        raise HTTPException(status_code=400, detail=f"Invalid action: {action}")
    return {"ok": True, "result": res, "status": mcp_manager.get_status()}


@app.get("/api/mcp/token")
async def get_mcp_token():
    """Access token for connecting an HTTP MCP client to the running server."""
    if not mcp_manager.is_running() or not mcp_manager.token:
        raise HTTPException(status_code=409, detail="MCP server is not running")
    return {"ok": True, "token": mcp_manager.token, "endpoint": mcp_manager.get_status()["endpoint"]}


@app.get("/api/models")
async def list_models(request: Request):
    """Models the chatbot can route to, and whether each has a saved key."""
    keys = auth_store.keys_for_requests(request.state.session)
    models = [{"id": SMART_AGENT, "label": SMART_AGENT_INFO["label"], "tier": 0, "provider": "local", "available": True}]
    for model_id, m in MODEL_CATALOG.items():
        models.append({
            "id": model_id, "label": m["label"], "tier": m["tier"], "provider": m["provider"],
            "available": is_available(model_id, keys),
        })
    return {"ok": True, "models": models}


@app.get("/api/tools")
async def list_tools():
    """Lists all 25 registered MCP tools with schema and descriptions."""
    tools_list = []
    for name, meta in TOOL_REGISTRY.items():
        tools_list.append({
            "name": name,
            "category": meta["category"],
            "description": meta["desc"],
            "parameters": meta.get("params", {}),
            "sample_query": meta.get("sample", ""),
        })
    return {"ok": True, "count": len(tools_list), "tools": tools_list}


@app.post("/api/tools/execute")
async def execute_tool_direct(req: DirectToolRequest):
    """Directly executes an MCP tool by name."""
    result = mcp_manager.execute_tool(req.tool_name, req.arguments)
    return {"ok": True, "tool": req.tool_name, "result": result}


@app.post("/api/chat")
async def chat_endpoint(req: ChatRequest, request: Request):
    """
    Main chatbot endpoint:
    1. Routes user prompt to the selected AI model (or Smart Autonomous Agent).
    2. Executes the corresponding MCP tool(s) in-process.
    3. Computes and records exact token consumption and costs.
    4. Returns formatted response, tool execution details, and live token metrics.
    """
    if not req.prompt.strip():
        raise HTTPException(status_code=400, detail="Prompt cannot be empty")

    result = await ai_engine.execute_query(
        prompt=req.prompt,
        model=req.model,
        api_keys=_chat_keys(req, request),
        history=[m.model_dump() for m in req.history],
    )
    result["dashboard_stats"] = token_tracker.get_summary()
    return result


def _chat_keys(req: "ChatRequest", request: Request) -> Dict[str, str]:
    """Saved keys, overridden by any key typed into Settings for this request."""
    api_keys = auth_store.keys_for_requests(request.state.session)
    api_keys.update({k: v for k, v in (req.api_keys or {}).items() if v})
    return api_keys


@app.post("/api/chat/stream")
async def chat_stream(req: ChatRequest, request: Request):
    """
    Same as /api/chat, but sends progress as it happens, one JSON object per
    line: {"type": "route"|"model"|"tool_start"|"tool_end"|"thinking"|"fallback", ...}
    and finally {"type": "done", "result": {...}} or {"type": "error", ...}.
    """
    if not req.prompt.strip():
        raise HTTPException(status_code=400, detail="Prompt cannot be empty")

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()

    def on_event(event: Dict[str, Any]) -> None:
        # May be called from a worker thread (tools run off the event loop).
        loop.call_soon_threadsafe(queue.put_nowait, event)

    async def run() -> None:
        try:
            result = await ai_engine.execute_query(
                prompt=req.prompt,
                model=req.model,
                api_keys=_chat_keys(req, request),
                history=[m.model_dump() for m in req.history],
                on_event=on_event,
            )
            result["dashboard_stats"] = token_tracker.get_summary()
            on_event({"type": "done", "result": result})
        except Exception as e:  # never leave the browser waiting
            on_event({"type": "error", "error": f"{type(e).__name__}: {e}"})

    async def events():
        task = asyncio.create_task(run())
        try:
            while True:
                event = await queue.get()
                yield json.dumps(event, default=str) + "\n"
                if event["type"] in ("done", "error"):
                    break
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(events(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store"})


@app.get("/api/tokens/stats")
async def get_token_stats():
    """Returns token analytics, costs, and interaction history."""
    return {"ok": True, "stats": token_tracker.get_summary()}


@app.post("/api/tokens/reset")
async def reset_token_stats():
    """Resets the token analytics and history."""
    token_tracker.reset()
    return {"ok": True, "stats": token_tracker.get_summary()}


@app.get("/api/limits")
async def get_model_limits(request: Request):
    """Per model: usage, the provider's limits, how much is left and when it resets."""
    keys = auth_store.keys_for_requests(request.state.session)
    available = {m: is_available(m, keys) for m in MODEL_CATALOG}
    used = rate_limits.used_models()
    shown = [m for m in MODEL_CATALOG if available[m] or m in used]
    return {"ok": True, "models": rate_limits.snapshot(shown, available), "now": time.time()}


class ModelLimitsUpdate(BaseModel):
    rpm: Optional[int] = None
    tpm: Optional[int] = None
    rpd: Optional[int] = None


@app.put("/api/limits/{model_id}")
async def set_model_limits(model_id: str, req: ModelLimitsUpdate):
    """Limits typed in by the user, for providers that don't report them (Gemini)."""
    if MODEL_CATALOG.get(model_id, {}).get("provider") != "gemini":
        raise HTTPException(status_code=400, detail="Only Gemini limits are set by hand; the others are reported live")
    for v in (req.rpm, req.tpm, req.rpd):
        if v is not None and not 0 <= v <= 100_000_000:
            raise HTTPException(status_code=400, detail="Limits must be between 0 and 100,000,000")
    rate_limits.set_user_limits(model_id, req.model_dump())
    return {"ok": True}


@app.get("/api/workspace")
async def get_workspace_info():
    """Lists repositories currently cloned in the sandboxed workspace."""
    status = mcp_manager.get_status()
    return {
        "ok": True,
        "workspace_root": status["workspace_root"],
        "cloned_repos": status["cloned_repos"],
    }


# --- Static Files / Frontend UI ---
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/login")
async def serve_login(request: Request):
    if auth_store.get_session(request.cookies.get(SESSION_COOKIE)):
        return RedirectResponse("/", status_code=303)
    return FileResponse(str(STATIC_DIR / "login.html"))


@app.get("/")
async def serve_index(request: Request):
    if not auth_store.get_session(request.cookies.get(SESSION_COOKIE)):
        return RedirectResponse("/login", status_code=303)
    index_file = STATIC_DIR / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file))
    return {"message": "GitHub Ops MCP Dashboard Backend Running"}


def main():
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8501)


if __name__ == "__main__":
    main()
