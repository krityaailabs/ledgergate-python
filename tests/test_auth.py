"""Sign-in: /mcp serves a request only with a valid access token; the health route stays open.

The tokens are made in tests/tokens.py with a key the server reads from a test key set, so no Keycloak runs.
"""

import base64
import json
import time

import anyio
import pytest
from cryptography.hazmat.primitives import serialization
from tokens import ADA, ISSUER, KEY, OTHER_KEY, RESOURCE, mint

from ledgergate.auth import JwtVerifier, KeysUnavailable


def unsigned() -> str:
    """alg "none": a token with no signature at all."""
    part = lambda value: base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b"=").decode()
    claims = json.loads(base64.urlsafe_b64decode(mint().split(".")[1] + "=="))
    return f"{part({'alg': 'none', 'typ': 'JWT', 'kid': 'test-key'})}.{part(claims)}."


def signed_with_the_public_key() -> str:
    """HS256 with Keycloak's PUBLIC key as the shared secret: the classic algorithm-confusion attack."""
    import hashlib
    import hmac
    pem = KEY.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    part = lambda value: base64.urlsafe_b64encode(value).rstrip(b"=").decode()
    head, body = part(json.dumps({"alg": "HS256", "typ": "JWT", "kid": "test-key"}).encode()), mint().split(".")[1]
    signature = hmac.new(pem, f"{head}.{body}".encode(), hashlib.sha256).digest()
    return f"{head}.{body}.{part(signature)}"

TOOLS_LIST = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"_meta": {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientInfo": {"name": "auth-test", "version": "1.0.0"},
    "io.modelcontextprotocol/clientCapabilities": {}}}}
HEADERS = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
           "MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "tools/list"}


def tools_list(http, token=None):
    headers = HEADERS | ({"Authorization": f"Bearer {token}"} if token is not None else {})
    return http.post("/mcp", headers=headers, json=TOOLS_LIST)


def test_health_needs_no_token(lab_http) -> None:
    assert lab_http.get("/healthz").status_code == 200


def test_a_valid_token_is_accepted(lab_http) -> None:
    reply = tools_list(lab_http, mint())
    assert reply.status_code == 200, reply.text
    assert "make_payment" in {tool["name"] for tool in reply.json()["result"]["tools"]}


def test_no_token_is_refused(lab_http) -> None:
    reply = tools_list(lab_http)
    assert reply.status_code == 401
    assert reply.headers["www-authenticate"].startswith("Bearer ")


@pytest.mark.parametrize("token", [
    pytest.param(lambda: mint(key=OTHER_KEY), id="signed-by-another-key"),
    pytest.param(lambda: mint()[:-4] + "AAAA", id="signature-changed"),
    pytest.param(lambda: mint(iss="http://127.0.0.1:8180/realms/ledgergate"), id="another-issuer"),
    pytest.param(lambda: mint(exp=int(time.time()) - 60), id="expired"),
    pytest.param(lambda: mint(exp=None), id="no-expiry"),
    pytest.param(lambda: mint(sub=None), id="no-subject"),
    pytest.param(lambda: mint(algorithm="HS256", key="a shared secret is not Keycloak's key"), id="hs256"),
    pytest.param(unsigned, id="alg-none"),
    pytest.param(signed_with_the_public_key, id="hs256-with-the-public-key"),
    pytest.param(lambda: "not-a-token", id="malformed"),
])
def test_a_bad_token_is_refused(lab_http, token) -> None:
    assert tools_list(lab_http, token()).status_code == 401


def test_keys_that_cannot_be_fetched_are_not_the_tokens_fault() -> None:
    # Nothing listens on port 1: the verifier must say so, not call a good token invalid.
    verifier = JwtVerifier(ISSUER, RESOURCE, "http://127.0.0.1:1/certs")
    with pytest.raises(KeysUnavailable):
        anyio.run(verifier.verify_token, mint())


# --- The payment's state now names the signed-in user (the token's "sub"), not the customer_id argument.

PAY = {"name": "make_payment", "arguments": {
    "customer_id": "C-1004", "from_account_id": "A-2006", "to_account_id": "A-2007", "amount": "1.00",
    "reference": "Auth test", "idempotency_key": "auth-test-0001"}}


def pay(http, token, extra=None):
    meta = TOOLS_LIST["params"]["_meta"] | {
        "io.modelcontextprotocol/clientCapabilities": {"elicitation": {"form": {}}}}
    body = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": PAY | {"_meta": meta} | (extra or {})}
    headers = HEADERS | {"Mcp-Method": "tools/call", "Mcp-Name": "make_payment",
                         "Authorization": f"Bearer {token}"}
    return http.post("/mcp", headers=headers, json=body).json()


def test_a_confirmation_from_another_signed_in_user_is_refused(lab_http) -> None:
    state = pay(lab_http, mint())["result"]["requestState"]          # Dara is asked to confirm
    answer = {"inputResponses": {"confirm": {"action": "accept", "content": {"confirm": True}}},
              "requestState": state}
    reply = pay(lab_http, mint(sub=ADA), answer)                      # Ada sends Dara's confirmation
    assert reply["error"]["code"] == -32602
    assert reply["error"]["message"] == "Invalid or expired requestState"


# Final pass (S03-B5, S06-B4): empty inputResponses are round one on both tracks (asked again), never a "no".
def test_empty_input_responses_are_round_one(lab_http) -> None:
    first = pay(lab_http, mint())["result"]
    again = pay(lab_http, mint(), {"inputResponses": {}, "requestState": first["requestState"]})["result"]
    assert again.get("resultType") == first.get("resultType") == "input_required"
    assert "inputRequests" in again and "structuredContent" not in again


# --- The 401 a client can act on (RFC 6750 3 and 3.1, RFC 9728 5.1), and the metadata document (RFC 9728) ---

METADATA_URL = "http://localhost:8080/.well-known/oauth-protected-resource/mcp"


def test_no_token_gets_the_metadata_address_and_no_error_code(lab_http) -> None:
    reply = tools_list(lab_http)
    assert reply.status_code == 401
    assert reply.headers["www-authenticate"] == f'Bearer resource_metadata="{METADATA_URL}", scope="ledgergate accounts:read"'


def test_a_refused_token_gets_invalid_token(lab_http) -> None:
    reply = tools_list(lab_http, mint(key=OTHER_KEY))
    assert reply.status_code == 401
    assert reply.headers["www-authenticate"] == (
        'Bearer error="invalid_token", error_description="Invalid or expired access token", '
        f'resource_metadata="{METADATA_URL}", scope="ledgergate accounts:read"')


def test_a_token_within_the_clock_skew_is_accepted(lab_http) -> None:
    assert tools_list(lab_http, mint(exp=int(time.time()) - 5)).status_code == 200


def test_the_metadata_document_names_keycloak(lab_http) -> None:
    reply = lab_http.get("/.well-known/oauth-protected-resource/mcp")        # no token needed
    assert reply.status_code == 200
    assert reply.json() == {"resource": "http://localhost:8080/mcp",
                            "authorization_servers": ["http://localhost:8180/realms/ledgergate"],
                            "scopes_supported": ["ledgergate", "accounts:read"], "bearer_methods_supported": ["header"],
                            "resource_name": "LedgerGate"}


def test_keys_that_cannot_be_fetched_get_503_and_no_challenge() -> None:
    from starlette.responses import PlainTextResponse
    from starlette.testclient import TestClient

    from ledgergate.auth import BearerGuard

    guarded = BearerGuard(PlainTextResponse("tool ran"), JwtVerifier(ISSUER, RESOURCE, "http://127.0.0.1:1/certs"))
    reply = TestClient(guarded).post("/mcp", headers={"Authorization": f"Bearer {mint()}"})
    assert reply.status_code == 503
    assert "www-authenticate" not in reply.headers
    assert reply.headers["retry-after"] == "30"
    assert reply.content == (b'{"error":"temporarily_unavailable","error_description":'
                             b'"The keys to check access tokens cannot be fetched. Try again later."}')


# Capstone F-6 (lectures 8.5 and 12.8): a refused token is never written to the log, only the reason.
def test_a_refused_token_is_not_in_the_log(lab_http, caplog) -> None:
    import logging

    marker = "capstone-not-a-token-6f3a"
    with caplog.at_level(logging.INFO):
        reply = lab_http.post("/mcp", headers={"Authorization": f"Bearer {marker}"},
                              json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert reply.status_code == 401
    assert "Refused an access token" in caplog.text
    assert marker not in caplog.text


# Final pass (S04-B1): the same claim rules on both tracks.
@pytest.mark.parametrize("claims", [
    {"sub": ""},                                     # an empty subject names nobody
    {"exp": str(int(time.time()) + 300)},            # "exp" must be a number, not a string
    {"iat": int(time.time()) + 3600},                # issued in the future (beyond the clock skew)
    {"azp": None},                                   # S05-B7: no client named, so nothing to bind a payment to
], ids=["empty-sub", "string-exp", "future-iat", "no-azp"])
def test_a_token_with_a_bad_claim_is_refused(claims) -> None:
    verifier = JwtVerifier(ISSUER, RESOURCE, __import__("os").environ["LEDGERGATE_JWKS_URL"])
    access, reason = anyio.run(verifier.verify, mint(**claims))
    assert access is None and reason


# Final pass (S04-B6): the header is read first, so a forged header is a 401 even while the keys cannot be fetched.
@pytest.mark.parametrize("forged", [unsigned, signed_with_the_public_key, lambda: mint(kid="")],
                         ids=["alg-none", "hs256", "no-kid"])
def test_a_forged_header_is_refused_without_fetching_keys(forged) -> None:
    verifier = JwtVerifier(ISSUER, RESOURCE, "http://127.0.0.1:1/certs")     # nothing listens on port 1
    access, reason = anyio.run(verifier.verify, forged())
    assert access is None and reason == "signature"


def test_an_unknown_key_is_refused_when_the_keys_are_cached_but_cannot_be_refreshed() -> None:
    import os

    verifier = JwtVerifier(ISSUER, RESOURCE, os.environ["LEDGERGATE_JWKS_URL"])
    assert anyio.run(verifier.verify, mint())[0] is not None                  # the key set is now cached
    verifier.keys.uri = "http://127.0.0.1:1/certs"                            # Keycloak goes away
    access, reason = anyio.run(verifier.verify, mint(kid="rotated-key"))
    assert access is None and reason == "signature"


# Final pass (S04-B2): only the exact metadata address is served, as on the Java track.
@pytest.mark.parametrize("suffix", ["", "/", "/other", "/mcp/", "/mcp/extra"])
def test_no_other_metadata_address_is_served(lab_http, suffix) -> None:
    reply = lab_http.get("/.well-known/oauth-protected-resource" + suffix, follow_redirects=False)
    assert reply.status_code == 404


# Final pass (S06-B2): round two checks the state first. A retry with a bad state and another customer's id is
# refused on the state, so it learns nothing about that customer (contract test 7 in s06 does it over HTTP).
def test_a_retry_with_a_bad_state_and_another_customer_is_refused_on_the_state(lab_http) -> None:
    answer = {"arguments": PAY["arguments"] | {"customer_id": "C-1001"},
              "inputResponses": {"confirm": {"action": "accept", "content": {"confirm": True}}},
              "requestState": "not-a-state"}
    error = pay(lab_http, mint(), answer)["error"]
    assert (error["code"], error["message"]) == (-32602, "Invalid or expired requestState")


# Final pass (S08-#18): a request from a web page of another site (its Origin header) is refused with 403.
def test_a_foreign_origin_is_refused(lab_http) -> None:
    headers = HEADERS | {"Authorization": f"Bearer {mint()}"}
    assert lab_http.post("/mcp", headers=headers | {"Origin": "http://evil.example"}, json=TOOLS_LIST).status_code == 403
    assert lab_http.post("/mcp", headers=headers, json=TOOLS_LIST).status_code == 200
