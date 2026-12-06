#!/bin/bash
# ==============================================================================
# Launch Script for GitHub Ops MCP AI Command Dashboard
# ==============================================================================

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

if [ ! -d ".venv" ]; then
    echo "Creating virtual environment..."
    python3 -m venv .venv
    .venv/bin/pip install --upgrade pip
    .venv/bin/pip install -e ".[dashboard]"
fi

echo "🚀 Starting GitHub Ops MCP AI Dashboard..."
echo "📍 Access the dashboard at: http://127.0.0.1:8501"
echo "⚙️  The standalone MCP server (for desktop AI apps) can be started from Settings."
echo ""

.venv/bin/uvicorn dashboard.server:app --host 127.0.0.1 --port 8501 --reload
