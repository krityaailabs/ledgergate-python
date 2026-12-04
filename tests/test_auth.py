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
