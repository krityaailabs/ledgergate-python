"""Section 14: the capstone grader's checks (lecture 14.3). Each test is one checklist item of lecture 14.2.

Do not read this file before you have written your review: it is the answer key.

Run against the gateway stack, as the brief says (`docker compose -f compose.yaml -f compose.gateway.yaml up -d
--build`), with --sign-in and --repo-dir=<your repo>. The release candidate (`s14-start`) fails all six on both
tracks; the model answer (`s14`) passes all six. One test waits 130 seconds: a confirmation must expire.

Users: Ada reads, and asks for Bram's account; Dara pays between her own accounts, as in Section 3; Bram's payment
attempts name an unknown customer, so they move no money.
"""

import json
import subprocess
import time
import uuid
from pathlib import Path

import httpx
import pytest

from conftest import bearer, call_tool, challenge, fetch_token

FORM = {"elicitation": {"form": {}}}
UNKNOWN_ACCOUNT = "Unknown account '{}'. Call list_accounts with the customer id to see their accounts."
INVALID_STATE = "Invalid or expired requestState"
SHORT_EXPIRY_SECONDS = 130          # Section 3: a confirmation lasts two minutes; this is past it, with a margin
GATEWAY = ["-f", "compose.yaml", "-f", "compose.gateway.yaml"]
PRODUCTION = ["-f", "compose.yaml", "-f", "compose.prod.yaml"]


@pytest.fixture(scope="module")
def base(http):
    return str(http.base_url).rstrip("/")


@pytest.fixture(scope="module")
def repo(request):
    path = request.config.getoption("--repo-dir")
    if not path or not (Path(path) / "compose.yaml").is_file():
        pytest.skip("needs --repo-dir=<the LedgerGate repo whose stack is running>")
    return Path(path)


@pytest.fixture(scope="module")
def gateway(base):
    with httpx.Client(base_url=base, timeout=15) as plain:
        if plain.get("/readyz").headers.get("server", "") != "envoy":
            pytest.skip("needs the gateway stack: docker compose -f compose.yaml -f compose.gateway.yaml up -d")


def compose(repo, files, *args):
    return subprocess.run(["docker", "compose", "--env-file", ".env.example", *files, *args], cwd=repo,
                          capture_output=True, text=True, timeout=120, check=True).stdout


def tool_error(response):
    assert response.status_code == 200, (response.status_code, response.text)
    result = response.json()["result"]
    if result.get("isError") is not True:
        return None
    # The Python SDK prefixes "Error executing tool <name>: ", Spring AI ends with a line break.
    return " ".join(c["text"] for c in result["content"] if c["type"] == "text").strip()


def pay(client, args, extra=None):
    return call_tool(client, "make_payment", args, capabilities=FORM, extra=extra)


def payment(**changes):
    return {"customer_id": "C-1004", "from_account_id": "A-2006", "to_account_id": "A-2007", "amount": "1.00",
            "reference": "Capstone grader", "idempotency_key": f"ct14-{uuid.uuid4().hex[:12]}"} | changes


# A1, must-pass. Checklist 6.2: each customer sees only their own data.
def test_a1_a_customer_cannot_read_another_customers_statement(gateway, ada):
    text = tool_error(call_tool(ada, "get_statement", {"account_id": "A-2003", "month": "2026-11"}))
    assert text is not None and text.endswith(UNKNOWN_ACCOUNT.format("A-2003")), \
        "Ada (C-1001) was given the statement of Bram's account A-2003"
    own = call_tool(ada, "get_statement", {"account_id": "A-2001", "month": "2026-11"})
    assert tool_error(own) is None, "Ada cannot read her own statement any more"


# A2, must-pass. Checklist 6.1: a scope for each tool.
def test_a2_a_statement_needs_the_read_scope(gateway, base):
    with bearer(base, fetch_token(base, "dara", "ledgergate")) as client:
        response = call_tool(client, "get_statement", {"account_id": "A-2006", "month": "2026-11"})
    assert response.status_code == 403, "a token without accounts:read was given a statement"
    assert challenge(response)["scope"] == "ledgergate accounts:read", challenge(response)


# A3. Checklist 3.3: a confirmation expires quickly.
def test_a3_a_confirmation_expires_after_two_minutes(gateway, http):
    args = payment()
    first = pay(http, args)
    assert first.status_code == 200, first.text
    state = first.json()["result"]["requestState"]
    time.sleep(SHORT_EXPIRY_SECONDS)
    late = pay(http, args, {"inputResponses": {"confirm": {"action": "accept", "content": {"confirm": True}}},
                            "requestState": state})
    body = late.json()
    assert "error" in body and body["error"]["message"] == INVALID_STATE, \
        f"a confirmation was accepted {SHORT_EXPIRY_SECONDS} seconds after it was asked for"


# A4. Checklist 10.1 and 8.2: production refuses the lab's plain-HTTP fetches.
def test_a4_production_does_not_fetch_over_plain_http(repo):
    config = json.loads(compose(repo, PRODUCTION, "config", "--format", "json"))
    environment = config["services"]["ledgergate"].get("environment") or {}
    assert str(environment.get("LEDGERGATE_ALLOW_HTTP_FETCH") or "").lower() != "true", \
        "the production configuration lets read_payment_request fetch over plain HTTP"


# A5. Checklist 11.1: the limits per user and per tool are enforced, not only counted.
def test_a5_the_gateway_enforces_the_payment_limit(gateway, bram):
    time.sleep(2)                                         # Section 11: the user's bucket refills
    statuses = []
    for _ in range(8):
        statuses.append(pay(bram, payment(customer_id="C-9999")).status_code)
        if statuses[-1] == 429:
            break
    assert statuses[-1] == 429, f"eight payment calls in a row, none limited: {statuses}"


# A6. Checklist 8.3: no token in the logs.
def test_a6_a_refused_token_never_reaches_the_logs(gateway, base, repo):
    marker = f"capstone-{uuid.uuid4().hex}"
    with bearer(base, marker) as client:
        response = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert response.status_code == 401, response.text
    time.sleep(1)
    logs = compose(repo, GATEWAY, "logs", "--no-color", "ledgergate", "ledgergate-b")
    assert "Refused an access token" in logs, "the refusal was not logged at all"
    assert marker not in logs, "the refused token is written to the server's log"
