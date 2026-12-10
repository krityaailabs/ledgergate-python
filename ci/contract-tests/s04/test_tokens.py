"""Section 4: LedgerGate accepts only access tokens its authorization server issued for it (work/s04/design.md).

These tests sign in where they need a token, through the server's own metadata, as an MCP client would
(conftest.py). Keycloak must be running with the realm from the repo's keycloak/ folder.
"""

import base64
import json
import time

import httpx
import pytest

from conftest import SignIn, call_tool, challenge, discover, rpc, sign_in

METADATA_PATH = "/.well-known/oauth-protected-resource/mcp"
INVALID = "Invalid or expired access token"
FORM = {"elicitation": {"form": {}}}


@pytest.fixture(scope="module")
def base(http):
    return str(http.base_url).rstrip("/")


@pytest.fixture(scope="module")
def anonymous(base):
    with httpx.Client(base_url=base, timeout=15) as client:
        yield client


@pytest.fixture(scope="module")
def found(base):
    """The server's metadata and Keycloak's, found the way a client finds them."""
    return discover(base + METADATA_PATH, base + "/mcp")


def tools_list(client, token=None):
    headers = {"Authorization": f"Bearer {token}"} if token is not None else {}
    return rpc(client, "tools/list", headers=headers)


def claims(token):
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


def refused_as_invalid(response, base):
    assert response.status_code == 401, response.text[:200]
    params = challenge(response)
    params.pop("scope", None)          # Section 6 adds the scope to start with; Section 4 is about the rest
    assert params == {"error": "invalid_token", "error_description": INVALID,
                      "resource_metadata": base + METADATA_PATH}, response.headers.get("www-authenticate")


def test_health_needs_no_token(anonymous):
    assert anonymous.get("/healthz").status_code == 200


def test_no_token_gets_401_and_the_metadata_address(anonymous, base):
    response = tools_list(anonymous)
    assert response.status_code == 401
    header = response.headers["www-authenticate"]
    assert header.startswith("Bearer ")
    # RFC 6750 3.1: a request with no token gets no error code; RFC 9728 5.1: where the metadata is.
    params = challenge(response)
    params.pop("scope", None)          # Section 6 adds the scope to start with; Section 4 is about the rest
    assert params == {"resource_metadata": base + METADATA_PATH}, header


def test_the_metadata_names_the_authorization_server(anonymous, base):
    response = anonymous.get(METADATA_PATH)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    document = response.json()
    assert document["resource"] == base + "/mcp"
    assert len(document["authorization_servers"]) == 1
    assert document["bearer_methods_supported"] == ["header"]
    assert "ledgergate" in document["scopes_supported"]       # Section 6 adds accounts:read
    _, server = discover(base + METADATA_PATH, base + "/mcp")      # its issuer checks out
    assert server["issuer"] == document["authorization_servers"][0]


def test_a_token_for_ledgergate_is_accepted(anonymous, found):
    token = sign_in(*found, "dara", "dara-local-only")
    assert claims(token)["aud"] == found[0]["resource"]
    response = tools_list(anonymous, token)
    assert response.status_code == 200, response.text[:200]


def test_a_token_for_another_server_is_refused(anonymous, base, found):
    # The lab: the same user, the same client, the same authorization server, but issued for Rewards.
    token = sign_in(*found, "dara", "dara-local-only", scope="rewards")
    assert claims(token)["aud"] != found[0]["resource"]
    refused_as_invalid(tools_list(anonymous, token), base)


def test_a_token_with_a_changed_payload_is_refused(anonymous, base, found):
    header, payload, signature = sign_in(*found, "dara", "dara-local-only").split(".")
    body = claims(f"{header}.{payload}.") | {"sub": "0d000000-0000-4000-8000-000000001001"}
    forged = base64.urlsafe_b64encode(json.dumps(body).encode()).rstrip(b"=").decode()
    refused_as_invalid(tools_list(anonymous, f"{header}.{forged}.{signature}"), base)


def test_an_expired_token_is_refused(anonymous, base, found):
    token = sign_in(*found, "dara", "dara-local-only", client_id="ledgergate-short-lived")
    assert tools_list(anonymous, token).status_code == 200        # valid now (within the clock skew)
    time.sleep(max(0, claims(token)["exp"] + 12 - time.time()))   # past exp and the 10 s skew servers allow
    refused_as_invalid(tools_list(anonymous, token), base)


def test_a_token_from_another_issuer_is_refused(anonymous, base, found):
    # Signed in through 127.0.0.1 instead of localhost: Keycloak signs with the same key, for the same audience,
    # but names another issuer.
    token = sign_in(*found, "dara", "dara-local-only", authority=f"127.0.0.1:{httpx.URL(found[1]['issuer']).port}")
    assert claims(token)["aud"] == found[0]["resource"]
    assert claims(token)["iss"] != found[1]["issuer"]
    refused_as_invalid(tools_list(anonymous, token), base)


def test_a_confirmation_from_another_signed_in_user_is_refused(base):
    payment = {"customer_id": "C-1004", "from_account_id": "A-2006", "to_account_id": "A-2007",
               "amount": "1.00", "reference": "Contract test s04", "idempotency_key": f"ct-s04-{time.time_ns()}"}
    with httpx.Client(base_url=base, timeout=15, auth=SignIn("dara", "dara-local-only")) as dara, \
            httpx.Client(base_url=base, timeout=15, auth=SignIn("ada", "ada-local-only")) as ada:
        state = call_tool(dara, "make_payment", payment, capabilities=FORM).json()["result"]["requestState"]
        answer = {"inputResponses": {"confirm": {"action": "accept", "content": {"confirm": True}}},
                  "requestState": state}
        reply = call_tool(ada, "make_payment", payment, capabilities=FORM, extra=answer).json()
    assert reply["error"]["code"] == -32602
    assert reply["error"]["message"] == "Invalid or expired requestState"
