"""Section 11: LedgerGate's two copies behind the gateway (work/s11/design.md, rules G1-G5).

Run against the gateway stack (`docker compose -f compose.yaml -f compose.gateway.yaml up -d --build`) with
--sign-in; on a stack without the gateway they skip. Use a freshly started gateway, or wait a minute after any
other run: the payment buckets hold a minute. The gateway is the same file in both repos; what differs behind it is the server.

Users: Dara (C-1004) pays between her own accounts, as in Section 3; Ada's payment attempts name an unknown
customer, so they move no money; Bram and Chen only read.
"""

import base64
import json
import time
import uuid

import httpx
import pytest

from conftest import call_tool, rpc

FORM = {"elicitation": {"form": {}}}


def payment(**changes):
    a = {"customer_id": "C-1004", "from_account_id": "A-2006", "to_account_id": "A-2007",
         "amount": "1.00", "reference": "Contract test s11", "idempotency_key": f"ct11-{uuid.uuid4().hex[:12]}"}
    a.update(changes)
    return a


def pay(client, args, extra=None):
    return call_tool(client, "make_payment", args, capabilities=FORM, extra=extra)


def yes(state):
    return {"inputResponses": {"confirm": {"action": "accept", "content": {"confirm": True}}},
            "requestState": state}


@pytest.fixture(autouse=True, scope="module")
def behind_the_gateway(request):
    # On the plain development stack (compose.yaml alone, as in the CI pipeline) there is no gateway: skip.
    with httpx.Client(base_url=request.config.getoption("--base-url"), timeout=15) as plain:
        server = plain.get("/readyz").headers.get("server", "")
    if server != "envoy":
        pytest.skip("needs the gateway stack: docker compose -f compose.yaml -f compose.gateway.yaml up -d")


@pytest.fixture(autouse=True)
def full_buckets():
    # Each user's bucket holds 20 calls and refills at 10 a second. Tests in a row by the same user could empty
    # it, and a test would then see a 429 meant for the one before. Two seconds refill it.
    time.sleep(2)


def statuses(responses):
    return [r.status_code for r in responses]


# --- G1 (11.2): what the gateway cannot trust, it does not act on --------------------------------------

def test_a_request_without_the_current_version_is_answered_by_a_copy_not_the_gateway(http):
    rpc(http, "tools/list")                                            # the store holds the tools list now
    for version in (None, "2025-11-25"):
        drop = ("MCP-Protocol-Version",) if version is None else ()
        r = rpc(http, "tools/list", headers={"MCP-Protocol-Version": version} if version else None,
                drop_headers=drop)
        # Not from the gateway's store: LedgerGate itself refuses it with a JSON-RPC error.
        assert r.headers.get("x-gateway-cache") != "hit", (version, dict(r.headers))
        assert r.headers.get("x-ledgergate-copy") in ("ledgergate", "ledgergate-b"), dict(r.headers)
        assert r.status_code == 400, (version, r.status_code, r.text)
        assert r.json()["error"]["code"] in (-32020, -32022), r.text


def test_a_tool_call_without_the_current_version_is_not_routed_by_user(bram):
    # Without the current version the gateway does not trust the mirrored headers, so it does not pick a copy by
    # user: the call goes round robin, and each copy refuses it itself.
    replies = [rpc(bram, "tools/call", {"name": "get_branch_hours", "arguments": {"branch": "LG-001"}},
                   name="get_branch_hours", version="2025-11-25") for _ in range(4)]
    assert statuses(replies) == [400] * 4, statuses(replies)
    assert {r.headers.get("x-ledgergate-copy") for r in replies} == {"ledgergate", "ledgergate-b"}, \
        [dict(r.headers) for r in replies]


# --- G2 (11.2): one user's tool calls stay on one copy -----------------------------------------------------

def test_a_users_tool_calls_stay_on_one_copy_and_the_rest_is_spread(bram):
    calls = [call_tool(bram, "get_branch_hours", {"branch": "LG-001"}) for _ in range(6)]
    assert statuses(calls) == [200] * 6, statuses(calls)
    assert len({r.headers.get("x-ledgergate-copy") for r in calls}) == 1, [r.headers for r in calls]
    # server/discover is not a tool call, and the gateway never stores it (private): it goes to either copy.
    spread = {rpc(bram, "server/discover").headers.get("x-ledgergate-copy") for _ in range(4)}
    assert spread == {"ledgergate", "ledgergate-b"}, spread


def test_a_replayed_confirmation_is_refused_through_the_gateway(http):
    # Section 3's single-use confirmation holds only if the replay reaches the copy that recorded it.
    # With tool calls spread over both copies, the replay lands on the other copy and pays a second time.
    args = payment()
    first = pay(http, args)
    assert first.status_code == 200, first.text
    result = first.json()["result"]
    assert result["resultType"] == "input_required", result
    state = result["requestState"]
    confirmed = pay(http, args, extra=yes(state))
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["result"]["structuredContent"]["status"] == "completed", confirmed.text
    replay = pay(http, args, extra=yes(state))
    assert replay.status_code != 429, "the replay was stopped by the payment limit and never reached a copy"
    body = replay.json()
    assert "error" in body or body["result"].get("isError") is True, (
        "the same confirmation was accepted a second time", replay.text)


# --- G3 + G4 (11.3): limits per user, and per user and tool ------------------------------------------------

def test_one_user_is_limited_and_another_is_not(chen, ada):
    burst = [call_tool(chen, "get_branch_hours", {"branch": "LG-001"}) for _ in range(40)]
    limited = [r for r in burst if r.status_code == 429]
    assert limited, statuses(burst)
    assert all(r.status_code in (200, 429) for r in burst), statuses(burst)
    assert limited[0].headers.get("retry-after"), dict(limited[0].headers)
    other = call_tool(ada, "get_branch_hours", {"branch": "LG-001"})
    assert other.status_code == 200, other.text
    assert other.json()["result"].get("isError") is not True, other.text


def test_a_user_header_sent_by_the_client_cannot_use_up_another_users_limit(bram, request):
    # Bram's own call first, so his client has a token; its subject is what the gateway keys his bucket on.
    first = call_tool(bram, "get_branch_hours", {"branch": "LG-001"})
    assert first.status_code == 200, first.text
    payload = bram.auth.token.split(".")[1]
    sub = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))["sub"]
    # Someone with no token sends 40 calls that claim to be Bram. The gateway throws the claim away, so they
    # take nothing from Bram's bucket, and LedgerGate answers each with its own 401.
    with httpx.Client(base_url=request.config.getoption("--base-url"), timeout=15) as stranger:
        forged = [rpc(stranger, "tools/call", {"name": "get_branch_hours", "arguments": {"branch": "LG-001"}},
                      name="get_branch_hours", headers={"X-LedgerGate-User": sub}) for _ in range(40)]
    assert set(statuses(forged)) == {401}, statuses(forged)
    after = call_tool(bram, "get_branch_hours", {"branch": "LG-001"})
    assert after.status_code == 200, (after.status_code, after.text)


def test_the_payment_limit_is_per_tool(ada):
    # Ada names an unknown customer: each attempt is a tool error that moves no money, but it is a call.
    # Every request counts, including the first one LedgerGate answers with 403 until Ada's client asks for
    # the payment scope (Section 6), so the test calls until the gateway says no.
    attempts = []
    for _ in range(8):
        attempts.append(pay(ada, payment(customer_id="C-9999")))
        if attempts[-1].status_code == 429:
            break
    limited = attempts[-1]
    assert limited.status_code == 429, statuses(attempts)
    assert all(r.status_code == 200 for r in attempts[:-1]), statuses(attempts)
    assert limited.headers.get("x-ratelimit-limit") == "5", dict(limited.headers)
    # Retry-After is the wait until the payment bucket refills, not a fixed second: a client that obeys it
    # is not refused again at once.
    reset = int(limited.headers["x-ratelimit-reset"])
    assert limited.headers.get("retry-after") == str(max(reset, 1)), dict(limited.headers)
    # Her other tools are not held back by the payment limit.
    hours = call_tool(ada, "get_branch_hours", {"branch": "LG-001"})
    assert hours.status_code == 200, hours.text
    assert hours.json()["result"].get("isError") is not True, hours.text


# --- G5 (11.4): the gateway reuses only what the server marked public ----------------------------------

def test_the_tools_list_is_served_from_the_gateway_store(http):
    rpc(http, "tools/list")
    time.sleep(2.1)                                                    # so that some of the time-to-live is used
    again = rpc(http, "tools/list")
    assert again.status_code == 200, again.text
    assert again.headers.get("x-gateway-cache") == "hit", dict(again.headers)
    body = again.json()
    sent = json.loads(again.request.read())
    assert body["id"] == sent["id"], (body["id"], sent["id"])        # the answer carries this request's id
    result = body["result"]
    assert result["cacheScope"] == "public"
    assert 0 < result["ttlMs"] <= 298000, result["ttlMs"]           # what is left of the server's time-to-live
    assert {t["name"] for t in result["tools"]} >= {"make_payment", "get_branch_hours"}


@pytest.mark.parametrize("case", ["cursor", "requestState", "origin", "method"])
def test_a_request_the_server_would_treat_differently_is_not_served_from_the_store(http, case):
    rpc(http, "tools/list")                                            # the store holds the tools list now
    if case == "origin":
        r = rpc(http, "tools/list", headers={"Origin": "https://shop.example"})
    elif case == "method":                                             # the header says tools/list, the body does not
        r = rpc(http, "prompts/list", headers={"Mcp-Method": "tools/list"})
    else:
        r = rpc(http, "tools/list", {case: "c2V0LTI"})
    assert r.headers.get("x-gateway-cache") != "hit", (case, dict(r.headers))
    assert r.headers.get("x-ledgergate-copy") in ("ledgergate", "ledgergate-b"), (case, dict(r.headers))


def test_a_caller_without_a_token_is_not_served_from_the_store(http, request):
    rpc(http, "tools/list")                                            # the store holds the tools list now
    with httpx.Client(base_url=request.config.getoption("--base-url"), timeout=15) as anonymous:
        r = rpc(anonymous, "tools/list")
    assert r.status_code == 401, (r.status_code, r.text)
    assert r.headers.get("x-gateway-cache") != "hit"


def test_a_private_result_is_never_served_from_the_store(http):
    replies = [rpc(http, "server/discover") for _ in range(2)]
    for r in replies:
        assert r.status_code == 200, r.text
        assert r.json()["result"]["cacheScope"] == "private"
        assert r.headers.get("x-gateway-cache") != "hit", dict(r.headers)
