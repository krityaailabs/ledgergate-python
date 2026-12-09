"""Section 7.5: machine-to-machine access. A service account's token is handled like any other token.

Tokens come from tests/tokens.py. A service account in Keycloak has no user name and an azp of its own client; the
bank's realm gives the sync client a customer_id (C-2001) and no payments scope.
"""

from tokens import mint

BASE = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2026-07-28"}
META = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
        "io.modelcontextprotocol/clientInfo": {"name": "machine-test", "version": "1.0.0"},
        "io.modelcontextprotocol/clientCapabilities": {}}
SYNC = {"sub": "0d000000-0000-4000-8000-0000000020aa", "azp": "tidewater-ledger-sync",
        "scope": "ledgergate accounts:read", "customer_id": "C-2001", "preferred_username": None}
NOT_LINKED = "This sign-in is not linked to a bank customer."
UNKNOWN = "Unknown account 'A-2001'. Call list_accounts with the customer id to see their accounts."


def post(http, token, method, name=None, arguments=None):
    headers = BASE | {"Mcp-Method": method, "Authorization": f"Bearer {token}"}
    params = {"_meta": META} | ({"name": name, "arguments": arguments or {}} if name else {})
    if name:
        headers["Mcp-Name"] = name
    return http.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})


def test_discover_lists_the_client_credentials_extension(lab_http) -> None:
    reply = post(lab_http, mint(**SYNC), "server/discover")
    assert reply.status_code == 200, reply.text
    extensions = reply.json()["result"]["capabilities"]["extensions"]
    assert extensions == {"io.modelcontextprotocol/oauth-client-credentials": {}}


def test_a_service_account_reads_only_its_customers_transactions(lab_http) -> None:
    own = post(lab_http, mint(**SYNC), "tools/call", "list_transactions", {"account_id": "A-2101"})
    assert own.status_code == 200
    assert not own.json()["result"].get("isError")
    assert len(own.json()["result"]["structuredContent"]["transactions"]) == 3
    other = post(lab_http, mint(**SYNC), "tools/call", "list_transactions", {"account_id": "A-2001"})
    result = other.json()["result"]
    assert result["isError"] and result["content"][0]["text"].endswith(UNKNOWN)


def test_a_service_token_without_a_customer_is_not_linked(lab_http) -> None:
    token = mint(**SYNC | {"customer_id": None, "azp": "bank-reconciler"})
    reply = post(lab_http, token, "tools/call", "list_accounts", {"customer_id": "C-2001"})
    result = reply.json()["result"]
    assert result["isError"] and result["content"][0]["text"].endswith(NOT_LINKED)


def test_a_service_token_cannot_make_a_payment(lab_http) -> None:
    args = {"customer_id": "C-2001", "from_account_id": "A-2101", "to_account_id": "A-2102", "amount": "25.00",
            "reference": "test", "idempotency_key": "s07-machine-0001"}
    reply = post(lab_http, mint(**SYNC), "tools/call", "make_payment", args)
    assert reply.status_code == 403
    assert 'error="insufficient_scope"' in reply.headers["www-authenticate"]
    assert 'scope="ledgergate payments:write"' in reply.headers["www-authenticate"]
