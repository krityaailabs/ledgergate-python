"""Final pass: checks for fixes that exist only on top of tag s14 (branch `solutions`).

Each test names the backlog item it closes. Run with the other folders, against the stack the folder's comment
names; the gateway and observability checks skip on a stack without them, as s11 and s12 do.
"""

import base64
import json
import re
import time
import uuid

import httpx
import pytest

from conftest import call_tool, challenge, rpc

FORM = {"elicitation": {"form": {}}}
METADATA_PATH = "/.well-known/oauth-protected-resource/mcp"
BAD_CURSOR = "This cursor is not valid for this account. Start again without a cursor."
WAIT_SECONDS = 30


def result_of(response):
    assert response.status_code == 200, response.text[:300]
    return response.json()["result"]


def error_text(result):
    assert result["isError"] is True, result
    return " ".join(c["text"] for c in result["content"] if c["type"] == "text")


def payment(**changes):
    a = {"customer_id": "C-1004", "from_account_id": "A-2006", "to_account_id": "A-2007", "amount": "1.00",
         "reference": "Contract test final", "idempotency_key": f"ctf-{uuid.uuid4().hex[:12]}"}
    a.update(changes)
    return a


def pay(http, args, extra=None):
    return call_tool(http, "make_payment", args, capabilities=FORM, extra=extra)


def accept(state):
    return {"inputResponses": {"confirm": {"action": "accept", "content": {"confirm": True}}}, "requestState": state}


# --- inputs (Section 2) -------------------------------------------------------------------------------------

def test_an_account_id_that_is_an_object_is_a_tool_error(http):     # S02-B4: only the type can be the reason
    error_text(result_of(call_tool(http, "get_account", {"account_id": {"id": "A-2006"}})))


def test_a_limit_given_as_a_string_is_a_tool_error(http):          # S02-B5: the same strict rule on both tracks
    error_text(result_of(call_tool(http, "list_transactions", {"account_id": "A-2006", "limit": "5"})))


def test_a_cursor_whose_position_has_a_sign_is_refused(http):      # S02-B6
    cursor = base64.urlsafe_b64encode(b"A-2006:+3").decode().rstrip("=")
    text = error_text(result_of(call_tool(http, "list_transactions", {"account_id": "A-2006", "cursor": cursor})))
    assert BAD_CURSOR in text


# --- payments (Section 3) -----------------------------------------------------------------------------------

def test_the_payment_status_is_one_of_two_words_in_the_output_schema(http):     # S03-B2
    tools = {t["name"]: t for t in result_of(rpc(http, "tools/list"))["tools"]}
    status = tools["make_payment"]["outputSchema"]["properties"]["status"]
    assert sorted(status["enum"]) == ["cancelled", "completed"]


def test_empty_input_responses_are_round_one_not_a_no(http):      # S03-B5, S06-B4
    args = payment()
    first = result_of(pay(http, args))
    assert first["resultType"] == "input_required"
    again = result_of(pay(http, args, {"inputResponses": {}, "requestState": first["requestState"]}))
    assert again["resultType"] == "input_required" and "structuredContent" not in again


def test_asking_again_with_the_same_key_returns_the_whole_same_result(http):     # S03-B6
    args = payment()
    state = result_of(pay(http, args))["requestState"]
    done = result_of(pay(http, args, accept(state)))["structuredContent"]
    assert done["status"] == "completed"
    again = result_of(pay(http, args))
    assert again["resultType"] == "complete" and again["structuredContent"] == done


# --- authorization (Section 6) ------------------------------------------------------------------------------

@pytest.mark.parametrize("name", [["make_payment"], {"tool": "make_payment"}, 7])
def test_a_tool_name_that_is_not_a_string_is_invalid_params(http, name):     # S06-B6, S06-B16
    params = {"name": name, "arguments": {}}
    response = rpc(http, "tools/call", params, name="make_payment")
    if response.status_code == 429 and response.headers.get("server") == "envoy":
        # Behind the gateway, Mcp-Name make_payment draws on the user's payment bucket (5 a minute), which the
        # payments of s11 and s14 can leave empty. It refills each minute: wait once, then ask again.
        time.sleep(61)
        response = rpc(http, "tools/call", params, name="make_payment")
    assert response.status_code == 400, response.text[:300]
    assert response.json()["error"]["code"] == -32602


# --- deployment (Section 10) --------------------------------------------------------------------------------

def test_an_anonymous_initialize_gets_a_401_with_a_challenge(http):     # S10-#17
    base = str(http.base_url).rstrip("/")
    body = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-11-25", "capabilities": {},
                       "clientInfo": {"name": "contract-tests", "version": "1.0.0"}}}
    with httpx.Client(base_url=base, timeout=15) as anonymous:
        response = anonymous.post("/mcp", json=body, headers={"Accept": "application/json, text/event-stream"})
    assert response.status_code == 401
    assert challenge(response)["resource_metadata"] == base + METADATA_PATH


# --- the gateway (Section 11) -------------------------------------------------------------------------------

def test_through_the_gateway_an_old_version_with_a_false_name_is_refused(http, request):     # S11-#13
    with httpx.Client(base_url=request.config.getoption("--base-url"), timeout=15) as plain:
        if plain.get("/readyz").headers.get("server", "") != "envoy":
            pytest.skip("needs the gateway stack: docker compose -f compose.yaml -f compose.gateway.yaml up -d")
    params = {"name": "list_accounts", "arguments": {"customer_id": "C-1004"}}
    response = rpc(http, "tools/call", params, name="get_branch_hours", version="2025-11-25")
    assert response.status_code == 400, response.text[:300]
    assert response.json()["error"]["code"] == -32022


# --- observability (Sections 12 and 13) ---------------------------------------------------------------------

@pytest.fixture(scope="module")
def prometheus(request):
    try:
        httpx.get(f"{request.config.getoption('--jaeger-url')}/api/v3/services", timeout=3).raise_for_status()
    except httpx.HTTPError:
        pytest.skip("no observability stack (Jaeger not reachable)")
    return request.config.getoption("--prometheus-url")


def test_no_metric_label_holds_any_customer_account_or_card_id(prometheus):     # S12-#18: a wider pattern
    reply = httpx.get(f"{prometheus}/api/v1/series", params={"match[]": '{job="ledgergate"}'}, timeout=5).json()
    values = {value for series in reply["data"] for value in series.values()}
    assert values and not [v for v in values if re.search(r"[CAK]-\d+", v)]


def test_a_request_with_no_token_is_counted_as_missing(http, prometheus):     # S13-#7: the raw counter
    query = 'sum(ledgergate_auth_refusals_total{reason="missing"})'

    def count():
        result = httpx.get(f"{prometheus}/api/v1/query", params={"query": query}, timeout=5).json()["data"]["result"]
        return float(result[0]["value"][1]) if result else 0.0

    before = count()
    base = str(http.base_url).rstrip("/")
    for _ in range(3):
        assert httpx.post(f"{base}/mcp", json={}, headers={"Content-Type": "application/json"},
                          timeout=5).status_code == 401
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline and count() < before + 3:
        time.sleep(1)
    assert count() >= before + 3, json.dumps({"before": before, "after": count()})
