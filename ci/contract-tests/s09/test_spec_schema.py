"""Section 9.5: every answer LedgerGate gives, checked against the specification's own JSON Schema.

`schema-2026-07-28.json` is `schema/2026-07-28/schema.json` from the specification repository
(github.com/modelcontextprotocol/modelcontextprotocol), commit e1effa0 (2026-12-03), unchanged since commit
2bbace5. It is the machine-readable form of the revision: every message, result and error has a definition.

Three kinds of check:
- the envelope: each answer is a JSON-RPC result or a JSON-RPC error, as the schema defines them;
- the result: each result matches the definition for its method (DiscoverResult, ListToolsResult, ...);
- the tool's own promise: when a tool publishes an output schema, its structuredContent conforms to it
  (server/tools, "Output Schema": servers MUST provide structured results that conform to this schema).
"""

import json
import pathlib
import time

import pytest
from jsonschema import Draft202012Validator

from conftest import call_tool, rpc

SPEC = json.loads((pathlib.Path(__file__).parent / "schema-2026-07-28.json").read_text(encoding="utf-8"))
FORM = {"elicitation": {"form": {}}}


def problems(instance, definition):
    """Every way the instance breaks the named definition of the 2026-07-28 schema, one line each."""
    validator = Draft202012Validator({**SPEC, "$ref": f"#/$defs/{definition}"})
    return [f"{'/'.join(map(str, e.absolute_path)) or '(top)'}: {e.message[:160]}"
            for e in sorted(validator.iter_errors(instance), key=lambda e: list(e.absolute_path))]


def result_of(response, definition):
    """The answer is a JSON-RPC result whose result matches the definition; returns that result."""
    assert response.status_code == 200, response.text[:200]
    body = response.json()
    assert problems(body, "JSONRPCResultResponse") == []
    assert problems(body["result"], definition) == []
    return body["result"]


def error_of(response):
    body = response.json()
    assert problems(body, "JSONRPCErrorResponse") == []
    return body["error"]


@pytest.fixture(scope="module")
def tools(http):
    return {t["name"]: t for t in result_of(rpc(http, "tools/list"), "ListToolsResult")["tools"]}


# Arguments for one ordinary call of each tool, as the signed-in test user dara (customer C-1004).
CALLS = {
    "list_accounts": {"customer_id": "C-1004"},
    "get_account": {"account_id": "A-2006"},
    "list_transactions": {"account_id": "A-2006"},
    "get_branch_hours": {"branch": "LG-001"},
    "list_cards": {},
    "read_payment_request": {"url": "http://merchant-site/requests/INV-1001.json"},
}
# A LATER tool is skipped where it is not offered, so this file cannot see it vanish at a later tag: the folder of
# the section that adds it checks that it is there (get_statement: s14).
LATER = {   # tools a later section adds: checked from the tag that offers them (Section 14: the 1.0 release)
    "get_statement": {"account_id": "A-2006", "month": "2026-11"},
}
ASKS_FIRST = {   # tools that ask the user before they act: the first answer is an InputRequiredResult
    "make_payment": {"customer_id": "C-1004", "from_account_id": "A-2006", "to_account_id": "A-2007",
                     "amount": "1.00", "reference": "Contract test s09", "idempotency_key": "placeholder"},
    "book_branch_appointment": {"branch": "LG-002", "topic": "a mortgage"},
}


def test_discover_matches_the_schema(http):
    result = result_of(rpc(http, "server/discover"), "DiscoverResult")
    assert "2026-07-28" in result["supportedVersions"]


def test_the_tool_list_matches_the_schema(tools):
    known = set(CALLS) | set(ASKS_FIRST)
    assert known <= set(tools) <= known | set(LATER), "a tool was added or removed: give it a call here"


def offered(tools, name):
    if name not in tools:
        pytest.skip(f"{name} is added by a later section")


@pytest.mark.parametrize("name", sorted(set(CALLS) | set(ASKS_FIRST) | set(LATER)))
def test_each_tool_definition_and_its_schemas_are_valid(tools, name):
    offered(tools, name)
    assert problems(tools[name], "Tool") == []
    Draft202012Validator.check_schema(tools[name]["inputSchema"])        # a valid JSON Schema object
    if "outputSchema" in tools[name]:
        Draft202012Validator.check_schema(tools[name]["outputSchema"])


@pytest.mark.parametrize("name", sorted(set(CALLS) | set(LATER)))
def test_each_result_matches_the_schema_and_the_tools_output_schema(http, tools, name):
    offered(tools, name)
    result = result_of(call_tool(http, name, (CALLS | LATER)[name]), "CallToolResult")
    if name == "list_cards" and result.get("isError") is True and getattr(http.auth, "token", None):
        # list_cards exchanges the user's token at Keycloak. On a long run the sign-in session behind the token can
        # end before the token does, and the exchange is refused: sign in again once, then call again.
        http.auth.token = None
        result = result_of(call_tool(http, name, CALLS[name]), "CallToolResult")
    assert result.get("isError") is not True, result["content"]
    output_schema = tools[name].get("outputSchema")
    if output_schema is not None:
        assert "structuredContent" in result
        found = sorted(e.message[:160] for e in Draft202012Validator(output_schema).iter_errors(result["structuredContent"]))
        assert found == []


@pytest.mark.parametrize("name", sorted(ASKS_FIRST))
def test_a_question_for_the_user_matches_the_schema(http, name):
    arguments = dict(ASKS_FIRST[name])
    if "idempotency_key" in arguments:
        arguments["idempotency_key"] = f"ct-s09-{time.time_ns()}"
    result = result_of(call_tool(http, name, arguments, capabilities=FORM), "InputRequiredResult")
    assert result["resultType"] == "input_required"


def test_a_tool_execution_error_is_a_result_with_is_error(http):
    result = result_of(call_tool(http, "get_branch_hours", {"branch": "LG-999"}), "CallToolResult")
    assert result["isError"] is True


def test_an_unknown_tool_is_a_protocol_error(http):
    error = error_of(call_tool(http, "no_such_tool", {}))
    assert error["code"] == -32602


def test_an_unsupported_version_is_a_protocol_error_the_schema_defines(http):
    response = rpc(http, "tools/list", version="2025-06-18")
    assert response.status_code == 400
    assert problems(response.json(), "UnsupportedProtocolVersionError") == []
