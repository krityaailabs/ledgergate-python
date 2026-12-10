"""Section 1: the 2026-07-28 stateless protocol, checked over plain HTTP.

Every assertion is tied to a sentence of the specification; the page is named in
the comment above each test.
"""

from conftest import META_SERVER_INFO, PROTOCOL_VERSION, call_tool, meta, rpc

ELICITATION = {"elicitation": {"form": {}}}
HOURS_LG001 = {
    "branch_code": "LG-001",
    "name": "Harbour Street",
    "city": "Northbridge",
    "opens": "09:00",
    "closes": "17:00",
    "open_saturday": True,
}


# --- basic/transports/streamable-http: one endpoint, POST only -----------------

def test_get_on_the_mcp_endpoint_is_405(http):
    response = http.get("/mcp", headers={"MCP-Protocol-Version": PROTOCOL_VERSION})
    assert response.status_code == 405


def test_no_session_id_is_ever_issued(http):
    response = rpc(http, "server/discover")
    assert "mcp-session-id" not in {k.lower() for k in response.headers}


# --- basic/patterns/subscriptions: the stream the client asks for -----------------

def test_subscriptions_listen_opens_an_event_stream(http):
    body = {"jsonrpc": "2.0", "id": 900, "method": "subscriptions/listen",
            "params": {"_meta": meta(), "notifications": {"toolsListChanged": True}}}
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
               "MCP-Protocol-Version": PROTOCOL_VERSION, "Mcp-Method": "subscriptions/listen"}
    with http.stream("POST", "/mcp", json=body, headers=headers) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")


# --- server/discover -----------------------------------------------------------

def test_discover_reports_versions_capabilities_and_identity(http):
    response = rpc(http, "server/discover")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    result = response.json()["result"]
    assert result["resultType"] == "complete"
    assert PROTOCOL_VERSION in result["supportedVersions"]
    assert "tools" in result["capabilities"]
    info = result["_meta"][META_SERVER_INFO]
    assert info["name"] == "ledgergate"
    assert info["version"] == "0.1.0"


# --- server/utilities/caching ----------------------------------------------------

def test_discover_carries_caching_hints(http):
    result = rpc(http, "server/discover").json()["result"]
    assert isinstance(result["ttlMs"], int) and result["ttlMs"] >= 0
    assert result["cacheScope"] in ("public", "private")


def test_tools_list_is_cacheable_for_five_minutes_by_anyone(http):
    result = rpc(http, "tools/list").json()["result"]
    assert result["resultType"] == "complete"
    assert result["ttlMs"] == 300_000
    assert result["cacheScope"] == "public"


# --- server/tools ----------------------------------------------------------------

def test_tools_list_names_schemas_and_hints(http):
    tools = {t["name"]: t for t in rpc(http, "tools/list").json()["result"]["tools"]}
    # Later sections add tools; a server at any later tag still offers these two.
    assert {"get_branch_hours", "book_branch_appointment"} <= set(tools)

    hours = tools["get_branch_hours"]
    assert hours["inputSchema"]["required"] == ["branch"]
    assert hours["annotations"]["readOnlyHint"] is True
    assert set(hours["outputSchema"]["properties"]) == set(HOURS_LG001)

    booking = tools["book_branch_appointment"]
    assert sorted(booking["inputSchema"]["required"]) == ["branch", "topic"]
    assert booking["annotations"]["readOnlyHint"] is False


def test_tools_list_order_is_deterministic(http):
    first = [t["name"] for t in rpc(http, "tools/list").json()["result"]["tools"]]
    second = [t["name"] for t in rpc(http, "tools/list").json()["result"]["tools"]]
    assert first == second


def test_tool_call_returns_structured_content(http):
    response = call_tool(http, "get_branch_hours", {"branch": "LG-001"})
    assert response.status_code == 200
    result = response.json()["result"]
    assert result["resultType"] == "complete"
    assert not result.get("isError", False)
    assert result["structuredContent"] == HOURS_LG001
    assert result["content"][0]["type"] == "text"
    assert result["_meta"][META_SERVER_INFO]["name"] == "ledgergate"


def test_a_failed_tool_is_a_normal_result_with_is_error(http):
    response = call_tool(http, "get_branch_hours", {"branch": "LG-999"})
    assert response.status_code == 200
    result = response.json()["result"]
    assert result["isError"] is True
    text = result["content"][0]["text"]
    assert text.count("Unknown branch code") == 1


def test_unknown_tool_is_a_protocol_error(http):
    # server/tools, Error Handling: "Unknown tool" is a protocol error, not a failed tool.
    response = call_tool(http, "close_the_bank", {})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == -32602


def test_a_leftover_session_header_is_ignored(http):
    # streamable-http, Earlier Revisions: a session header from an old client is ignored.
    response = rpc(http, "tools/list", headers={"Mcp-Session-Id": "left-over"})
    assert response.status_code == 200


# --- basic/transports/streamable-http, "Request Metadata" -----------------------

def assert_rpc_error(response, status, code):
    assert response.status_code == status
    assert response.json()["error"]["code"] == code


def test_method_header_must_match_the_body(http):
    response = rpc(http, "tools/call", {"name": "get_branch_hours", "arguments": {"branch": "LG-001"}},
                   name="get_branch_hours", headers={"Mcp-Method": "tools/list"})
    assert_rpc_error(response, 400, -32020)


def test_name_header_must_match_the_body(http):
    response = rpc(http, "tools/call", {"name": "get_branch_hours", "arguments": {"branch": "LG-001"}},
                   name="book_branch_appointment")
    assert_rpc_error(response, 400, -32020)


def test_name_header_is_required_on_tools_call(http):
    response = rpc(http, "tools/call", {"name": "get_branch_hours", "arguments": {"branch": "LG-001"}})
    assert_rpc_error(response, 400, -32020)


def test_method_header_is_required(http):
    response = rpc(http, "tools/list", drop_headers=("Mcp-Method",))
    assert_rpc_error(response, 400, -32020)


# --- basic: required _meta fields; basic/versioning ----------------------------

def test_request_without_meta_is_invalid_params(http):
    response = rpc(http, "tools/list", with_meta=False)
    assert_rpc_error(response, 400, -32602)


def test_unsupported_version_lists_the_supported_ones(http):
    response = rpc(http, "tools/list", version="1900-01-01")
    assert_rpc_error(response, 400, -32022)
    assert PROTOCOL_VERSION in response.json()["error"]["data"]["supported"]


LEGACY_INITIALIZE = {"jsonrpc": "2.0", "id": 99, "method": "initialize",
                     "params": {"protocolVersion": "2025-11-25", "capabilities": {},
                                "clientInfo": {"name": "old-client", "version": "1.0.0"}}}
LEGACY_HEADERS = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}


def test_the_old_handshake_is_refused_with_the_supported_versions(http):
    response = http.post("/mcp", json=LEGACY_INITIALIZE,
                         headers={**LEGACY_HEADERS, "MCP-Protocol-Version": "2025-11-25",
                                  "Mcp-Method": "initialize"})
    assert_rpc_error(response, 400, -32022)
    assert response.json()["error"]["data"]["supported"] == [PROTOCOL_VERSION]


def test_an_unmodified_old_client_gets_no_session(http):
    # A real pre-2026 client sends no Mcp-Method header. Either rejection is valid:
    # header missing (-32020) or version unsupported (-32022).
    response = http.post("/mcp", json=LEGACY_INITIALIZE,
                         headers={**LEGACY_HEADERS, "MCP-Protocol-Version": "2025-11-25"})
    assert response.status_code == 400
    assert response.json()["error"]["code"] in (-32020, -32022)
    assert "mcp-session-id" not in {k.lower() for k in response.headers}


def test_a_request_without_the_version_header_is_refused(http):
    response = rpc(http, "tools/list", drop_headers=("MCP-Protocol-Version",))
    assert response.status_code == 400
    assert "error" in response.json()
    assert "mcp-session-id" not in {k.lower() for k in response.headers}


def test_unknown_method_is_404(http):
    response = rpc(http, "bank/close")
    assert_rpc_error(response, 404, -32601)


# --- basic/patterns/mrtr and client/elicitation --------------------------------

BOOKING = {"branch": "LG-002", "topic": "a mortgage"}


def first_round(http):
    response = call_tool(http, "book_branch_appointment", BOOKING, capabilities=ELICITATION)
    assert response.status_code == 200
    return response.json()["result"]


def test_first_call_returns_input_required_not_a_result(http):
    result = first_round(http)
    assert result["resultType"] == "input_required"
    assert "ttlMs" not in result
    (key, request), = result["inputRequests"].items()
    assert request["method"] == "elicitation/create"
    assert "Calder Quay" in request["params"]["message"]
    assert request["params"]["requestedSchema"]["properties"]["confirm"]["type"] == "boolean"
    assert isinstance(result["requestState"], str) and result["requestState"]


def retry(http, result, answer, state=None):
    key = next(iter(result["inputRequests"]))
    extra = {"inputResponses": {key: answer},
             "requestState": state if state is not None else result["requestState"]}
    return call_tool(http, "book_branch_appointment", BOOKING, capabilities=ELICITATION, extra=extra)


def test_retry_with_an_accepted_answer_books(http):
    response = retry(http, first_round(http), {"action": "accept", "content": {"confirm": True}})
    result = response.json()["result"]
    assert result["resultType"] == "complete"
    assert result["structuredContent"] == {"branch_code": "LG-002", "topic": "a mortgage",
                                           "status": "booked"}


def test_retry_with_a_declined_answer_does_not_book(http):
    response = retry(http, first_round(http), {"action": "decline"})
    assert response.json()["result"]["structuredContent"]["status"] == "cancelled"


def test_tampered_request_state_is_rejected(http):
    result = first_round(http)
    forged = result["requestState"][:-4] + "AAAA"
    response = retry(http, result, {"action": "accept", "content": {"confirm": True}}, state=forged)
    body = response.json()
    assert "error" in body or body["result"].get("isError") is True
    assert "structuredContent" not in body.get("result", {})


def test_a_retry_without_request_state_is_rejected(http):
    # basic/patterns/mrtr: state that influences what the server does must be verified.
    # Answers that arrive without it cannot book.
    result = first_round(http)
    key = next(iter(result["inputRequests"]))
    extra = {"inputResponses": {key: {"action": "accept", "content": {"confirm": True}}}}
    response = call_tool(http, "book_branch_appointment", BOOKING, capabilities=ELICITATION, extra=extra)
    assert_rpc_error(response, 400, -32602)


def test_an_answer_for_one_booking_cannot_confirm_another(http):
    # basic/patterns/mrtr: bind the state to the originating request and its parameters.
    result = first_round(http)
    key = next(iter(result["inputRequests"]))
    extra = {"inputResponses": {key: {"action": "accept", "content": {"confirm": True}}},
             "requestState": result["requestState"]}
    other = {"branch": "LG-001", "topic": "a mortgage"}
    response = call_tool(http, "book_branch_appointment", other, capabilities=ELICITATION, extra=extra)
    body = response.json()
    assert body.get("result", {}).get("structuredContent", {}).get("status") != "booked"
    assert "error" in body or body["result"].get("isError") or \
        body["result"]["resultType"] == "input_required"


def test_client_without_elicitation_is_refused(http):
    response = call_tool(http, "book_branch_appointment", BOOKING, capabilities={})
    assert_rpc_error(response, 400, -32021)
