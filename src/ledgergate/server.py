"""LedgerGate: the MCP server of a fictional retail bank.

This file only wires things together: the server, its tools, the health route, sign-in and the protocol guard.
The tools live in ledgergate/tools/, one module per area; the bank's data and types in ledgergate/bank/.
"""

import os
from urllib.parse import urlsplit

from mcp.server import CacheHint, MCPServer
from mcp.server.auth.routes import create_protected_resource_routes
from mcp.server.extension import Extension
from mcp.server.request_state import RequestStateSecurity
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import AnyHttpUrl
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.routing import Route

from ledgergate import auth, lifecycle, logs, settings, telemetry
from ledgergate.modern_only import ModernOnly
from ledgergate.tools import (
    accounts,
    branches,
    cards,
    payment_requests,
    payments,
    statements,
    transactions,
)

SERVER_NAME = "ledgergate"
SERVER_VERSION = "0.1.0"
TOOLS_LIST_TTL_MS = 300_000


# Section 10.2: in production, unsafe settings stop the server here, before it listens.
settings.check_production()
# Section 12: logs as JSON lines with trace ids, and traces and metrics to the Collector, when configured.
logs.setup()
telemetry.setup(SERVER_VERSION)


def _request_state_security() -> RequestStateSecurity:
    """Every copy of the server must share this key, or a retry that reaches another copy fails.

    Without the variable the key is random per process, which is fine for one copy.
    """
    secret = settings.secret("LEDGERGATE_REQUEST_STATE_SECRET")   # Section 10: or the file request-state
    ttl = float(os.environ.get("LEDGERGATE_REQUEST_STATE_TTL_SECONDS", "120"))   # a short expiry
    if secret:
        return RequestStateSecurity(keys=[secret.encode()], ttl=ttl)
    return RequestStateSecurity.ephemeral(ttl=ttl)


def _allowed_hosts() -> list[str]:
    """Host names this server answers to, on any port. Anything else gets a 421."""
    raw = os.environ.get(
        "LEDGERGATE_ALLOWED_HOSTS",
        "localhost:*,127.0.0.1:*,[::1]:*,ledgergate:*,host.docker.internal:*",
    )
    return [host.strip() for host in raw.split(",") if host.strip()]


class ClientCredentialsExtension(Extension):
    """Section 7.5: tells machine clients that LedgerGate accepts tokens from the client credentials grant.

    It adds the identifier to the "extensions" map of the server/discover result and nothing else: the checks on
    the token (issuer, audience, scope, customer) are the ones every request already goes through.
    """

    identifier = "io.modelcontextprotocol/oauth-client-credentials"


mcp = MCPServer(
    SERVER_NAME,
    title="LedgerGate",
    version=SERVER_VERSION,
    instructions="Preview server for a fictional retail bank. All data is synthetic.",
    cache_hints={"tools/list": CacheHint(ttl_ms=TOOLS_LIST_TTL_MS, scope="public")},
    request_state_security=_request_state_security(),
    extensions=[ClientCredentialsExtension()],
    # Section 12: runs inside the SDK's own span for each request: the client, the metric and the audit record.
    middleware=[telemetry.Observe()],
)

TOOL_NAMES = [
    *branches.register(mcp), *accounts.register(mcp), *transactions.register(mcp),
    *payments.register(mcp), *cards.register(mcp), *payment_requests.register(mcp),
    *statements.register(mcp),   # release 1.0
]
telemetry.set_tools(TOOL_NAMES)     # Section 12: only these names appear on a metric label or in an audit record


@mcp.custom_route("/healthz", methods=["GET"])
async def healthz(request: Request) -> Response:
    return JSONResponse({"status": "ok", "server": SERVER_NAME, "version": SERVER_VERSION})


@mcp.custom_route("/readyz", methods=["GET"])
async def readyz(request: Request) -> Response:
    """Section 10.3: 200 while this copy wants new work, 503 once shutdown has begun. No token needed."""
    if lifecycle.ready():
        return JSONResponse({"status": "UP"})
    return JSONResponse({"status": "OUT_OF_SERVICE"}, status_code=503)


app = mcp.streamable_http_app(
    json_response=True,
    transport_security=TransportSecuritySettings(allowed_hosts=_allowed_hosts()),
)
# A tool call needs its tool's scope (checked after the protocol checks, so it runs inside ModernOnly).
app.add_middleware(auth.ScopeGuard, tool_scopes=auth.TOOL_SCOPES)
app.add_middleware(ModernOnly, tool_names=TOOL_NAMES)
# Every call to /mcp needs an access token from Keycloak, checked before anything else (added last: runs first).
app.add_middleware(auth.BearerGuard, verifier=auth.JwtVerifier(auth.ISSUER, auth.RESOURCE, auth.JWKS_URL))
# RFC 9728: where a client learns who issues our tokens. No token needed to read it.
app.router.routes.extend(create_protected_resource_routes(
    resource_url=AnyHttpUrl(auth.RESOURCE), authorization_servers=[AnyHttpUrl(auth.ISSUER)],
    scopes_supported=auth.SCOPES, resource_name="LedgerGate"))
# Only the exact address: Starlette would redirect the one with a trailing slash to it; Java answers 404 (RFC 9728 3.3).
app.router.routes.append(Route(urlsplit(auth.METADATA_URL).path + "/",
                               lambda request: PlainTextResponse("Not Found", status_code=404)))
