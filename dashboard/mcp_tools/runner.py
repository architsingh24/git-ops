"""
Runs MCP tools and manages the background MCP server process.

- execute_tool(): calls one tool from the registry and times it.
- start/stop/restart: the standalone MCP server (port 8000) that desktop AI
  clients such as Claude Desktop can connect to.
"""

import os
import secrets
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, Optional

from github_ops_mcp.sandbox import WORKSPACE_ROOT

from .registry import TOOL_REGISTRY

PROJECT_ROOT = Path(__file__).resolve().parents[2]
LOG_FILE = Path(os.environ.get("DASHBOARD_DATA_DIR") or Path.home() / ".github_ops_mcp") / "mcp_server.log"


class MCPProcessManager:
    """Manages the background FastMCP server process."""

    def __init__(self, host: str = "127.0.0.1", port: int = 8000):
        self.host = host
        self.port = port
        self.process: Optional[subprocess.Popen] = None
        self.started_at: Optional[float] = None
        self.mode = "http"
        # Bearer token HTTP clients must send; a new one each time it starts.
        self.token: Optional[str] = None

    def is_running(self) -> bool:
        if self.process is None:
            return False
        return self.process.poll() is None

    def start(self) -> Dict[str, Any]:
        if self.is_running():
            return {
                "status": "already_running",
                "pid": self.process.pid if self.process else None,
                "port": self.port,
                "endpoint": f"http://{self.host}:{self.port}/mcp",
            }

        python_bin = sys.executable
        cmd = [
            python_bin,
            "-m",
            "github_ops_mcp.server",
            "--http",
            "--host",
            self.host,
            "--port",
            str(self.port),
        ]

        self.token = secrets.token_urlsafe(32)
        env = {**os.environ, "GITHUB_OPS_MCP_TOKEN": self.token}

        # Output goes to a log file: an unread pipe would eventually fill up
        # and freeze the server.
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        log = open(LOG_FILE, "ab")
        self.process = subprocess.Popen(
            cmd,
            stdout=log,
            stderr=subprocess.STDOUT,
            cwd=str(PROJECT_ROOT),
            env=env,
        )
        log.close()
        self.started_at = time.time()
        time.sleep(0.5)

        return {
            "status": "started",
            "pid": self.process.pid,
            "port": self.port,
            "endpoint": f"http://{self.host}:{self.port}/mcp",
            "uptime_seconds": 0,
        }

    def stop(self) -> Dict[str, Any]:
        if not self.is_running():
            return {"status": "not_running"}

        pid = self.process.pid if self.process else None
        if self.process:
            self.process.terminate()
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()
        self.process = None
        self.started_at = None
        self.token = None
        return {"status": "stopped", "previous_pid": pid}

    def restart(self) -> Dict[str, Any]:
        self.stop()
        time.sleep(0.5)
        return self.start()

    def get_status(self) -> Dict[str, Any]:
        running = self.is_running()
        uptime = int(time.time() - self.started_at) if (running and self.started_at) else 0

        # Scan workspace for cloned repos
        cloned_repos = []
        try:
            if WORKSPACE_ROOT.exists():
                for item in WORKSPACE_ROOT.iterdir():
                    if item.is_dir() and (item / ".git").exists():
                        cloned_repos.append(item.name)
        except Exception:
            pass

        return {
            "is_running": running,
            "pid": self.process.pid if running and self.process else None,
            "host": self.host,
            "port": self.port,
            "endpoint": f"http://{self.host}:{self.port}/mcp",
            "auth": "bearer token",
            "uptime_seconds": uptime,
            "workspace_root": str(WORKSPACE_ROOT),
            "cloned_repos": sorted(cloned_repos),
            "tools_count": len(TOOL_REGISTRY),
        }

    def execute_tool(self, tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """Directly invokes a tool function safely, capturing output and execution time."""
        if tool_name not in TOOL_REGISTRY:
            return {
                "ok": False,
                "error": f"Unknown tool: '{tool_name}'. Available tools: {list(TOOL_REGISTRY.keys())}",
                "execution_ms": 0,
            }

        tool_meta = TOOL_REGISTRY[tool_name]
        fn = tool_meta["fn"]

        start_time = time.perf_counter()
        try:
            # Execute with arguments
            result = fn(**arguments)
            elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)
            return {
                "ok": result.get("ok", True) if isinstance(result, dict) else True,
                "data": result.get("data", result) if isinstance(result, dict) else result,
                "error": result.get("error") if isinstance(result, dict) else None,
                "execution_ms": elapsed_ms,
            }
        except TypeError as e:
            elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)
            return {
                "ok": False,
                "error": f"Invalid arguments for {tool_name}: {e}",
                "execution_ms": elapsed_ms,
            }
        except Exception as e:
            elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)
            return {
                "ok": False,
                "error": f"Execution error in {tool_name}: {e}",
                "execution_ms": elapsed_ms,
            }


# Singleton manager instance
mcp_manager = MCPProcessManager(port=int(os.environ.get("GITHUB_OPS_MCP_PORT", "8000")))
