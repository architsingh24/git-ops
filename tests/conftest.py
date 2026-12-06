import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

# config.py reads WORKSPACE_ROOT at import time, so point it at a throwaway
# directory before any github_ops_mcp module is imported.
_WS = Path(tempfile.mkdtemp(prefix="gh-ops-ws-")).resolve()
os.environ["WORKSPACE_ROOT"] = str(_WS)
# Keep the dashboard's account/key file out of the real home directory.
os.environ["DASHBOARD_DATA_DIR"] = tempfile.mkdtemp(prefix="gh-ops-auth-")
# Tests use the TF-IDF intent model alone, so results don't depend on whether
# the optional embedding model is installed or has finished loading.
os.environ.setdefault("GITOPS_EMBEDDINGS", "0")


@pytest.fixture(scope="session")
def workspace() -> Path:
    yield _WS
    shutil.rmtree(_WS, ignore_errors=True)


def _git(cwd, *args):
    subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
        cwd=cwd, check=True, capture_output=True, text=True,
    )


@pytest.fixture
def repo(workspace):
    """A small local repo inside the workspace: main (2 commits) + dev (1 extra)."""
    path = workspace / "acme__demo"
    if path.exists():
        shutil.rmtree(path)
    path.mkdir()
    _git(path, "init", "-q", "-b", "main")
    (path / "README.md").write_text("hello\n")
    _git(path, "add", ".")
    _git(path, "commit", "-q", "-m", "first")
    (path / "README.md").write_text("hello\nworld\n")
    _git(path, "commit", "-q", "-am", "second")
    _git(path, "checkout", "-q", "-b", "dev")
    (path / "app.py").write_text("print('hi')\n")
    _git(path, "add", ".")
    _git(path, "commit", "-q", "-m", "add app")
    _git(path, "checkout", "-q", "main")
    yield "acme__demo"
    shutil.rmtree(path, ignore_errors=True)
