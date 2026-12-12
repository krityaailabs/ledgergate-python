"""Per-tool scopes (Section 6.4): a tool call needs the scope its tool needs, and the 403 says which.

Tokens come from tests/tokens.py; no Keycloak runs. Every case sends the request over HTTP to the app in-process.
"""

import pytest
from tokens import ADA, mint

from ledgergate.auth import TOOL_SCOPES

META_URL = "http://localhost:8080/.well-known/oauth-protected-resource/mcp"
BASE = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2026-07-28"}
META = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
        "io.modelcontextprotocol/clientInfo": {"name": "scope-test", "version": "1.0.0"},
        "io.modelcontextprotocol/clientCapabilities": {"elicitation": {"form": {}}}}
ARGS = {
    "list_accounts": {"customer_id": "C-1004"}, "get_account": {"account_id": "A-2006"}, "list_cards": {},
    "get_statement": {"account_id": "A-2006", "month": "2026-11"},
    "make_payment": {"customer_id": "C-1004", "from_account_id": "A-2006", "to_account_id": "A-2007",
                     "amount": "1.00", "reference": "Scope test", "idempotency_key": "scope-test-0001"},
}


def send(http, token, method="tools/call", name=None, arguments=None, header_name="same", extra=None):
    headers = BASE | {"Mcp-Method": method, "Authorization": f"Bearer {token}"}
    params = {"_meta": META} | ({"name": name, "arguments": arguments or {}} if name else {}) | (extra or {})
    if name:
        headers["Mcp-Name"] = name if header_name == "same" else header_name
    return http.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})


def refusal(tool_scope):
    return ('Bearer error="insufficient_scope", scope="ledgergate ' + tool_scope + f'", resource_metadata="{META_URL}", '
            f'error_description="This tool needs the scope {tool_scope}."')


def test_the_scope_map_is_the_one_the_lecture_shows() -> None:
    assert TOOL_SCOPES["make_payment"] == "payments:write"
    assert {t for t, s in TOOL_SCOPES.items() if s == "accounts:read"} >= {"list_accounts", "get_account", "list_cards"}


def test_reading_a_payment_request_needs_accounts_read_not_payments_write(lab_http) -> None:
    # Lecture 8.7: the new tool reads, so it needs the reading scope; the paying scope is no substitute.
    assert TOOL_SCOPES["read_payment_request"] == "accounts:read"
    reply = send(lab_http, mint(scope="ledgergate payments:write"), name="read_payment_request",
                 arguments={"url": "https://shop.example/request.json"})
    assert reply.status_code == 403
    assert reply.headers["www-authenticate"] == refusal("accounts:read")


@pytest.mark.parametrize("tool", sorted(ARGS))
def test_a_token_without_the_tools_scope_gets_403_and_the_scope_it_needs(lab_http, tool) -> None:
    reply = send(lab_http, mint(scope="ledgergate"), name=tool, arguments=ARGS[tool])
    assert reply.status_code == 403
    assert reply.headers["www-authenticate"] == refusal(TOOL_SCOPES[tool])
    assert reply.content == b"" and reply.headers["content-length"] == "0"


def test_the_scope_of_another_tool_is_no_substitute(lab_http) -> None:
    # No hierarchy: payments:write does not read, and accounts:read does not pay.
    assert send(lab_http, mint(scope="ledgergate payments:write"), name="list_accounts",
                arguments=ARGS["list_accounts"]).status_code == 403
    assert send(lab_http, mint(scope="ledgergate accounts:read"), name="make_payment",
                arguments=ARGS["make_payment"]).status_code == 403


def test_a_token_with_the_scope_reaches_the_tool(lab_http) -> None:
    assert send(lab_http, mint(scope="ledgergate accounts:read"), name="list_accounts",
                arguments=ARGS["list_accounts"]).status_code == 200


def test_tools_that_need_no_scope_and_tools_list_work_with_ledgergate_alone(lab_http) -> None:
    token = mint(scope="ledgergate")
    assert send(lab_http, token, method="tools/list").status_code == 200
    assert send(lab_http, token, name="get_branch_hours", arguments={"branch_code": "BR-001"}).status_code == 200


def test_the_retry_of_a_confirmation_is_checked_too(lab_http) -> None:
    # Round two of make_payment is a new request: a token that lost payments:write is refused again.
    answer = {"inputResponses": {"confirm": {"action": "accept", "content": {"confirm": True}}},
              "requestState": "whatever"}
    reply = send(lab_http, mint(scope="ledgergate accounts:read"), name="make_payment",
                 arguments=ARGS["make_payment"], extra=answer)
    assert reply.status_code == 403
    assert reply.headers["www-authenticate"] == refusal("payments:write")


def test_a_header_that_disagrees_with_the_body_is_the_protocols_400_not_a_403(lab_http) -> None:
    reply = send(lab_http, mint(scope="ledgergate"), name="make_payment", arguments=ARGS["make_payment"],
                 header_name="get_branch_hours")
    assert reply.status_code == 400


def test_an_unknown_tool_is_still_invalid_params(lab_http) -> None:
    reply = send(lab_http, mint(scope="ledgergate"), name="no_such_tool")
    assert reply.status_code == 400 and reply.json()["error"]["code"] == -32602


def test_a_scope_in_the_token_is_not_enough_without_ledgergate_in_the_audience(lab_http) -> None:
    assert send(lab_http, mint(aud="http://localhost:8090/mcp"), name="list_accounts",
                arguments=ARGS["list_accounts"]).status_code == 401      # the token check comes first


def test_the_sub_does_not_matter_to_the_scope_check(lab_http) -> None:
    assert send(lab_http, mint(sub=ADA, scope="ledgergate"), name="list_accounts",
                arguments=ARGS["list_accounts"]).status_code == 403


@pytest.mark.parametrize("name", [["make_payment"], {"tool": "make_payment"}, 7])
def test_a_tool_name_that_is_not_a_string_is_a_protocol_error_not_a_crash(lab_http, name) -> None:
    # Review 1 of Section 6: a list as the name used to reach the scope map and end in a 500.
    headers = BASE | {"Mcp-Method": "tools/call", "Mcp-Name": "make_payment", "Authorization": f"Bearer {mint()}"}
    reply = lab_http.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                                         "params": {"_meta": META, "name": name, "arguments": {}}})
    assert reply.status_code == 400, reply.text[:200]
    assert reply.json()["error"]["code"] == -32602   # a protocol error, before any scope check or tool (both tracks)


# Final pass (S06-B5): every tool call needs "ledgergate", as on the Java track; a listed tool its own scope too.
def test_a_tool_call_without_ledgergate_is_refused_even_for_a_tool_with_no_scope_of_its_own(lab_http) -> None:
    reply = send(lab_http, mint(scope="accounts:read"), name="get_branch_hours", arguments={"branch_code": "BR-001"})
    assert reply.status_code == 403
    assert reply.headers["www-authenticate"] == (
        f'Bearer error="insufficient_scope", scope="ledgergate", resource_metadata="{META_URL}", '
        'error_description="This tool needs the scope ledgergate."')
    reply = send(lab_http, mint(scope="accounts:read"), name="list_accounts", arguments=ARGS["list_accounts"])
    assert reply.status_code == 403
    assert 'scope="ledgergate accounts:read"' in reply.headers["www-authenticate"]


# Final pass (S11-#16): the version is checked first on both tracks: an old revision with a false Mcp-Name is told
# the supported versions (-32022), not that a header does not match (-32020).
def test_an_old_version_with_a_false_name_is_told_the_supported_versions(lab_http) -> None:
    headers = BASE | {"MCP-Protocol-Version": "2025-11-25", "Mcp-Method": "tools/call", "Mcp-Name": "get_branch_hours",
                      "Authorization": f"Bearer {mint()}"}
    reply = lab_http.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
        "_meta": META, "name": "list_accounts", "arguments": ARGS["list_accounts"]}})
    assert reply.status_code == 400
    assert reply.json()["error"]["code"] == -32022
    assert reply.json()["error"]["data"] == {"supported": ["2026-07-28"], "requested": "2025-11-25"}
