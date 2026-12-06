"""
GitHub Ops MCP server: registers the 25 tools and runs over stdio or HTTP.

- stdio (default): for Claude Desktop / Claude Code, which start the server
  themselves. Only that client can talk to it.
- HTTP (--http): listens on a local port, so it is locked down:
    * every request needs `Authorization: Bearer <token>`; the token comes from
      GITHUB_OPS_MCP_TOKEN, or a random one is generated and printed at start;
    * requests whose Host/Origin is not this machine are refused, so a web page
      you visit cannot reach the server (DNS-rebinding protection).
"""

import argparse
import hmac
import os
import secrets
import sys
from typing import Optional

from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from .tools import branches, comparison, discovery, issues_prs, repo_stats, repo_stats_ext, repo_summary, setup

TOKEN_ENV = "GITHUB_OPS_MCP_TOKEN"

TOOLS = [
    # Discovery
    discovery.search_repos,
    discovery.get_repo_info,
    discovery.summarize_readme,
    # Repo stats
    repo_stats.get_repo_stats,
    repo_stats.get_contributors,
    repo_stats.get_language_breakdown,
    repo_stats.get_topics,
    repo_stats.get_license,
    repo_stats.get_releases,
    # Repo stats (extended)
    repo_stats_ext.get_default_branch_protection,
    repo_stats_ext.get_commit_activity,
    repo_stats_ext.get_network_info,
    # Composite
    repo_summary.generate_repo_summary,
    # Setup
    setup.clone_repo,
    setup.pull_latest,
    # Branches
    branches.list_branches,
    branches.checkout_branch,
    branches.list_commits,
    branches.get_file_history,
    # Comparison
    comparison.get_status,
    comparison.get_diff,
    comparison.compare_branches,
    # Issues & PRs
    issues_prs.list_open_issues,
    issues_prs.list_pull_requests,
    issues_prs.get_pr_diff,
]


class StaticTokenVerifier:
    """Accepts exactly one shared bearer token."""

    def __init__(self, token: str):
        self._token = token

    async def verify_token(self, token: str) -> Optional[AccessToken]:
        if token and hmac.compare_digest(token, self._token):
            return AccessToken(token=token, client_id="local", scopes=[])
        return None


def build_server(http_token: Optional[str] = None, host: str = "127.0.0.1", port: int = 8000) -> FastMCP:
    """Create the server with every tool registered. Pass http_token for HTTP mode."""
    kwargs = {}
    if http_token:
        base = f"http://{host}:{port}"
        kwargs.update(
            host=host,
            port=port,
            token_verifier=StaticTokenVerifier(http_token),
            auth=AuthSettings(issuer_url=base, resource_server_url=f"{base}/mcp"),
            transport_security=TransportSecuritySettings(
                enable_dns_rebinding_protection=True,
                allowed_hosts=[f"127.0.0.1:{port}", f"localhost:{port}"],
                allowed_origins=[f"http://127.0.0.1:{port}", f"http://localhost:{port}"],
            ),
        )
    server = FastMCP("github-ops-mcp", **kwargs)
    for tool in TOOLS:
        server.tool()(tool)
    return server


# Module-level instance (stdio mode, and for code that lists the tools).
mcp = build_server()


def main() -> None:
    parser = argparse.ArgumentParser(description="GitHub Ops MCP server")
    parser.add_argument("--stdio", action="store_true", help="Run over stdio (default)")
    parser.add_argument("--http", action="store_true", help="Run over streamable HTTP (token required)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    if not args.http:
        mcp.run(transport="stdio")
        return

    if args.host not in ("127.0.0.1", "localhost"):
        print("Refusing to listen on a non-local address; use 127.0.0.1.", file=sys.stderr)
        sys.exit(2)
    token = os.environ.get(TOKEN_ENV)
    if not token:
        token = secrets.token_urlsafe(32)
        print(f"No {TOKEN_ENV} set; generated access token for this run:\n  {token}", file=sys.stderr)
    build_server(token, args.host, args.port).run(transport="streamable-http")


if __name__ == "__main__":
    main()
