"""Section 10: what a platform needs from LedgerGate, and what a client sees once it runs behind TLS.

Run against the development stack (compose.yaml, plain HTTP) as every other folder, and again against the
production-like stack (compose.yaml plus compose.prod.yaml) with
    SSL_CERT_FILE=.secrets/caddy-root.crt pytest s10 --base-url https://localhost:8443 --sign-in
The tests marked "behind TLS" run only when --base-url is an https address; over plain HTTP they are skipped.
"""

import httpx
import pytest

from conftest import challenge, discover, rpc

METADATA_PATH = "/.well-known/oauth-protected-resource/mcp"


@pytest.fixture(scope="module")
def base(http):
    return str(http.base_url).rstrip("/")


@pytest.fixture(scope="module")
def anonymous(base):
    with httpx.Client(base_url=base, timeout=15) as client:
        yield client


behind_tls = pytest.mark.skipif("not config.getoption('--base-url').startswith('https://')",
                                reason="behind TLS only: run with --base-url https://...")


def test_readiness_needs_no_token_and_says_up(anonymous):
    response = anonymous.get("/readyz")
    assert response.status_code == 200, response.text[:200]
    assert response.json() == {"status": "UP"}


def test_health_still_answers_as_before(anonymous):
    assert anonymous.get("/healthz").status_code == 200


def test_readiness_is_not_an_mcp_method(anonymous):
    # A probe is plain HTTP: no protocol headers, no token, and nothing under the MCP endpoint.
    assert anonymous.post("/readyz", json={}).status_code in (405, 401, 403)


@behind_tls
def test_behind_tls_the_resource_and_its_authorization_server_are_https(base):
    resource, authorization_server = discover(base + METADATA_PATH, base + "/mcp")
    assert resource["resource"] == base + "/mcp"
    assert all(issuer.startswith("https://") for issuer in resource["authorization_servers"])
    # MCP authorization, communication security: every authorization server endpoint MUST be HTTPS.
    for name in ("issuer", "authorization_endpoint", "token_endpoint", "jwks_uri"):
        assert authorization_server[name].startswith("https://"), (name, authorization_server[name])


@behind_tls
def test_behind_tls_the_challenge_points_at_the_https_metadata(anonymous, base):
    response = rpc(anonymous, "tools/list")
    assert response.status_code == 401
    assert challenge(response)["resource_metadata"] == base + METADATA_PATH


@behind_tls
def test_behind_tls_a_signed_in_client_lists_the_tools(http):
    response = rpc(http, "tools/list")
    assert response.status_code == 200, response.text[:200]
    assert any(tool["name"] == "list_accounts" for tool in response.json()["result"]["tools"])


OLD_INITIALIZE = {"jsonrpc": "2.0", "id": 8, "method": "initialize",
                  "params": {"protocolVersion": "2025-11-25", "capabilities": {},
                             "clientInfo": {"name": "old-client", "version": "1.0.0"}}}


def test_an_old_handshake_with_no_modern_headers_is_told_the_supported_versions(http):
    # 10.9: an unmodified old client sends initialize with none of the 2026-07-28 headers. A modern-only server
    # SHOULD name its versions in any error to initialize (versioning, "Backward Compatibility").
    response = http.post("/mcp", json=OLD_INITIALIZE,
                         headers={"Content-Type": "application/json",
                                  "Accept": "application/json, text/event-stream"})
    assert response.status_code == 400, response.text[:200]
    error = response.json()["error"]
    assert error["code"] == -32022
    assert error["data"]["supported"] == ["2026-07-28"]
    assert "2026-07-28" in error["message"]
    assert "mcp-session-id" not in {k.lower() for k in response.headers}
