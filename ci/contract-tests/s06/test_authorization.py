"""Section 6: authorization inside the server (work/s06/design.md, decisions D-41 to D-46).

Per-tool scopes with a 403 that names the scope; step-up; the customer is the one in the token; the Cards API
reached by token exchange. Needs --sign-in and the stack's Keycloak and `cards` service (compose.yaml from
tag s06). Tests of a 403 use tokens with exactly the scopes they name (conftest.fetch_token, no step-up).
"""

import base64
import json
import time
import uuid
from decimal import Decimal

import httpx
import pytest

from conftest import bearer, call_tool, challenge, discover, fetch_token, rpc, sign_in

METADATA_PATH = "/.well-known/oauth-protected-resource/mcp"
FORM = {"elicitation": {"form": {}}}
READ = "ledgergate accounts:read"
ALL = "ledgergate accounts:read payments:write"
UNKNOWN_CUSTOMER = "Unknown customer '{}'. Customer ids look like C-1001."
UNKNOWN_ACCOUNT = "Unknown account '{}'. Call list_accounts with the customer id to see their accounts."
NOT_THEIRS = "Account 'A-2001' does not belong to customer 'C-1004'."
NOT_LINKED = "This sign-in is not linked to a bank customer."
INVALID_STATE = "Invalid or expired requestState"
CARDS = {
    "C-1001": [{"card_id": "K-3001", "account_id": "A-2001", "type": "debit", "last4": "4821", "status": "active"}],
    "C-1004": [{"card_id": "K-3004", "account_id": "A-2006", "type": "debit", "last4": "2648", "status": "active"},
               {"card_id": "K-3005", "account_id": "A-2007", "type": "debit", "last4": "5193", "status": "active"}],
}


@pytest.fixture(scope="module")
def base(http):
    return str(http.base_url).rstrip("/")


def claims(token):
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


def refusal(base, tool_scope):
    return {"error": "insufficient_scope", "scope": f"ledgergate {tool_scope}", "resource_metadata": base + METADATA_PATH,
            "error_description": f"This tool needs the scope {tool_scope}."}


def text_of(response):
    result = response.json()["result"]
    assert result["isError"] is True, result
    # Spring AI ends a tool error with a line break; the text itself is what both tracks must agree on.
    return " ".join(c["text"] for c in result["content"] if c["type"] == "text").strip()


def payment(**changes):
    args = {"customer_id": "C-1004", "from_account_id": "A-2006", "to_account_id": "A-2007", "amount": "1.00",
            "reference": "Contract test s06", "idempotency_key": f"ct-s06-{uuid.uuid4().hex[:12]}"}
    return args | changes


def pay(client, args, extra=None):
    return call_tool(client, "make_payment", args, capabilities=FORM, extra=extra)


def confirm(state):
    return {"inputResponses": {"confirm": {"action": "accept", "content": {"confirm": True}}}, "requestState": state}


def balance(client, account_id):
    result = call_tool(client, "get_account", {"account_id": account_id}).json()["result"]
    return Decimal(result["structuredContent"]["balance"])


# 1
def test_the_metadata_lists_the_minimal_scopes_and_the_401_names_them(base):
    with httpx.Client(base_url=base, timeout=15) as anonymous:
        assert anonymous.get(METADATA_PATH).json()["scopes_supported"] == ["ledgergate", "accounts:read"]
        response = rpc(anonymous, "tools/list")
    assert response.status_code == 401
    # RFC 6750 3.1: no token, so no error code; the scope says what to start with.
    assert challenge(response) == {"resource_metadata": base + METADATA_PATH, "scope": READ}


# 2
def test_a_token_with_only_ledgergate_cannot_read_accounts(base):
    with bearer(base, fetch_token(base, "dara", "ledgergate")) as client:
        assert rpc(client, "tools/list").status_code == 200
        assert call_tool(client, "get_branch_hours", {"branch": "LG-001"}).status_code == 200
        asked = {"list_accounts": {"customer_id": "C-1004"}, "get_account": {"account_id": "A-2006"},
                 "list_transactions": {"account_id": "A-2006"}, "list_cards": {}}
        for tool, arguments in asked.items():                # every tool that reads a customer's data
            response = call_tool(client, tool, arguments)
            assert response.status_code == 403, tool
            assert challenge(response) == refusal(base, "accounts:read"), tool
            assert response.content == b"" and response.headers["content-length"] == "0", tool


# 3
def test_a_read_only_token_cannot_pay_and_no_money_moves(base, http):
    before = balance(http, "A-2006")
    with bearer(base, fetch_token(base, "dara", READ)) as client:
        response = pay(client, payment())
    assert response.status_code == 403
    assert challenge(response) == refusal(base, "payments:write")
    assert balance(http, "A-2006") == before


# 4
def test_asking_again_with_the_union_of_the_scopes_gets_the_question(base):
    token = fetch_token(base, "dara", ALL)                  # what a client asks for after the 403 in test 3
    assert set(claims(token)["scope"].split()) >= set(ALL.split())     # it keeps accounts:read
    with bearer(base, token) as client:
        result = pay(client, payment()).json()["result"]
        assert result["resultType"] == "input_required"
        assert call_tool(client, "list_accounts", {"customer_id": "C-1004"}).json()["result"]["isError"] is False


# 5
def test_a_customer_sees_only_her_own_data(http):
    own = call_tool(http, "list_accounts", {"customer_id": "C-1004"}).json()["result"]
    assert [a["account_id"] for a in own["structuredContent"]["accounts"]] == ["A-2006", "A-2007"]
    for other in ("C-1001", "C-9999"):                       # another customer, and one that does not exist
        assert text_of(call_tool(http, "list_accounts", {"customer_id": other})).endswith(UNKNOWN_CUSTOMER.format(other))
    for tool in ("get_account", "list_transactions"):
        for account in ("A-2001", "A-9999"):                 # Ada's account, and one that does not exist
            assert text_of(call_tool(http, tool, {"account_id": account})).endswith(UNKNOWN_ACCOUNT.format(account))
        assert call_tool(http, tool, {"account_id": "A-2006"}).json()["result"]["isError"] is False


# 6
def test_a_payment_is_for_the_signed_in_customer_and_her_own_account(http):
    assert text_of(pay(http, payment(customer_id="C-1001"))).endswith(UNKNOWN_CUSTOMER.format("C-1001"))
    assert text_of(pay(http, payment(from_account_id="A-2001"))).endswith(NOT_THEIRS)


# 7
def test_a_confirmation_replayed_by_another_user_is_rejected(base):
    with bearer(base, fetch_token(base, "dara", ALL)) as dara, bearer(base, fetch_token(base, "ada", ALL)) as ada:
        args = payment()
        before = balance(dara, "A-2006")
        state = pay(dara, args).json()["result"]["requestState"]
        reply = pay(ada, args, confirm(state))
        assert reply.status_code == 400
        assert reply.json()["error"]["code"] == -32602 and reply.json()["error"]["message"] == INVALID_STATE
        assert balance(dara, "A-2006") == before


# 8
def test_a_confirmation_retried_without_its_scope_is_rejected_then_completes_once(base):
    with bearer(base, fetch_token(base, "dara", ALL)) as full, bearer(base, fetch_token(base, "dara", READ)) as weak:
        args = payment()
        before = balance(full, "A-2006")
        state = pay(full, args).json()["result"]["requestState"]
        reply = pay(weak, args, confirm(state))
        assert reply.status_code == 403 and challenge(reply) == refusal(base, "payments:write")
        assert balance(full, "A-2006") == before                                  # nothing moved
        # The state binds the user and the client, not the token: a token with the scope completes it.
        with bearer(base, fetch_token(base, "dara", ALL)) as again:
            done = pay(again, args, confirm(state)).json()["result"]["structuredContent"]
        assert done["status"] == "completed"
        assert balance(full, "A-2006") == before - Decimal("1.00")


# 9
def test_list_cards_answers_for_the_signed_in_customer(http, ada):
    tools = {t["name"]: t for t in rpc(http, "tools/list").json()["result"]["tools"]}
    card = tools["list_cards"]
    assert card["title"] == "List your cards" and card["annotations"]["readOnlyHint"] is True
    assert card["inputSchema"].get("properties", {}) == {}
    assert "cards" in card["outputSchema"]["properties"]
    assert call_tool(http, "list_cards", {}).json()["result"]["structuredContent"] == {"cards": CARDS["C-1004"]}
    assert call_tool(ada, "list_cards", {}).json()["result"]["structuredContent"] == {"cards": CARDS["C-1001"]}


# 10
def test_the_cards_api_refuses_a_ledgergate_token(request, base):
    cards = request.config.getoption("--cards-url").rstrip("/")
    token = fetch_token(base, "dara", READ)                  # a good token, for LedgerGate
    with httpx.Client(timeout=15) as client:
        refused = client.get(cards + "/cards", headers={"Authorization": f"Bearer {token}"})
    assert refused.status_code == 401
    assert refused.headers["www-authenticate"].startswith('Bearer error="invalid_token"')


# 11
def test_the_cards_api_is_published_on_this_machine_for_the_demo(request):
    cards = request.config.getoption("--cards-url").rstrip("/")
    assert httpx.get(cards + "/healthz", timeout=15).status_code == 200
    assert httpx.get(cards + "/cards", timeout=15).status_code == 401       # no token, no cards
