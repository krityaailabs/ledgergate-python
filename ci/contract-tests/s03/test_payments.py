"""Section 3: make_payment, a tool that moves money, checked over plain HTTP (work/s03/design.md).

Payments go between C-1004's two accounts only, so Section 2's numbers never move. Balances change on
every run, so the tests compare before and after rather than fixed values.
"""

import uuid
from decimal import Decimal

from conftest import call_tool, rpc

FORM = {"elicitation": {"form": {}}}
INVALID_STATE = "Invalid or expired requestState"


def key():
    return f"ct-{uuid.uuid4().hex[:12]}"


def payment(k, **changes):
    a = {"customer_id": "C-1004", "from_account_id": "A-2006", "to_account_id": "A-2007",
         "amount": "1.00", "reference": "Contract test", "idempotency_key": k}
    a.update(changes)
    return a


def pay(http, args, extra=None, capabilities=FORM):
    return call_tool(http, "make_payment", args, capabilities=capabilities, extra=extra)


def yes(state, confirm=True, action="accept"):
    answer = {"action": action}
    if action == "accept":
        answer["content"] = {"confirm": confirm}
    return {"inputResponses": {"confirm": answer}, "requestState": state}


def balance(http, account_id):
    r = call_tool(http, "get_account", {"account_id": account_id}).json()["result"]
    return Decimal(r["structuredContent"]["balance"])


def first_round(http, args):
    r = pay(http, args)
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    assert result["resultType"] == "input_required", result
    return result


def error_text(response):
    result = response.json()["result"]
    assert result["isError"] is True, result
    return " ".join(c["text"] for c in result["content"] if c["type"] == "text")


def rpc_error(response):
    body = response.json()
    assert "error" in body, body
    return response.status_code, body["error"]["code"], body["error"]["message"]


# --- 3.5: the tool says it is risky ---------------------------------------------------

def test_make_payment_is_listed_as_destructive_and_idempotent(http):
    tools = {t["name"]: t for t in rpc(http, "tools/list").json()["result"]["tools"]}
    hints = tools["make_payment"]["annotations"]
    assert hints["readOnlyHint"] is False and hints["destructiveHint"] is True
    assert hints["idempotentHint"] is True and hints["openWorldHint"] is False
    assert {"payment_id", "status", "balance_after"} <= set(tools["make_payment"]["outputSchema"]["properties"])


# --- checks before anything is asked (design: tool errors, in order) --------------------

def test_errors_the_model_can_act_on(http, ada, chen):
    # Section 6: each case runs as the customer whose data it uses (Dara, Ada, Chen).
    cases = [
        (http, payment(key(), customer_id="C-9999"), "Unknown customer 'C-9999'. Customer ids look like C-1001."),
        (http, payment(key(), to_account_id="A-9999"), "Unknown account 'A-9999'. Call list_accounts with the customer id to see their accounts."),
        (ada, payment(key(), customer_id="C-1001"), "Account 'A-2006' does not belong to customer 'C-1001'."),
        (http, payment(key(), to_account_id="A-2006"), "The two accounts must be different."),
        (chen, payment(key(), from_account_id="A-2005", customer_id="C-1003"), "Account 'A-2005' is frozen and accepts no payments."),
        (http, payment(key(), amount="1.5"), "amount must be a positive decimal with two places, for example 25.00."),
        (http, payment(key(), amount="0.00"), "amount must be a positive decimal with two places, for example 25.00."),
        (http, payment(key(), amount="２.００"), "amount must be a positive decimal with two places, for example 25.00."),  # fullwidth digits
        (http, payment(key(), reference=""), "reference must be 1 to 40 characters."),
        (http, payment("short"), "idempotency_key must be 8 to 64 letters, digits or dashes."),
        (chen, payment(key(), from_account_id="A-2004", to_account_id="A-2001", customer_id="C-1003"), "Both accounts must use the same currency."),
        (http, payment(key(), amount="9999999.00"), "Not enough money in 'A-2006'"),
    ]
    for client, args, expected in cases:
        text = error_text(pay(client, args))
        assert expected in text, (args, text)


def test_a_client_without_forms_is_refused(http):
    code = rpc_error(pay(http, payment(key()), capabilities={}))[:2]
    assert code == (400, -32021)


# --- 3.6: confirmation with input-required ---------------------------------------------

def test_the_first_call_asks_and_moves_nothing(http):
    before = balance(http, "A-2006")
    result = first_round(http, payment(key()))
    question = result["inputRequests"]["confirm"]
    assert question["method"] == "elicitation/create"
    assert question["params"]["message"] == 'Pay 1.00 GBP from A-2006 to A-2007, reference "Contract test"?'
    assert isinstance(result["requestState"], str) and result["requestState"]
    assert balance(http, "A-2006") == before


def test_a_confirmed_payment_moves_the_money_once(http):
    k = key()
    a_before, b_before = balance(http, "A-2006"), balance(http, "A-2007")
    state = first_round(http, payment(k))["requestState"]
    done = pay(http, payment(k), yes(state)).json()["result"]["structuredContent"]
    assert done["status"] == "completed" and done["payment_id"].startswith("P-")
    assert Decimal(done["balance_after"]) == a_before - Decimal("1.00")
    assert balance(http, "A-2006") == a_before - Decimal("1.00")
    assert balance(http, "A-2007") == b_before + Decimal("1.00")


def test_a_declined_payment_is_cancelled_and_moves_nothing(http):
    k = key()
    before = balance(http, "A-2006")
    state = first_round(http, payment(k))["requestState"]
    done = pay(http, payment(k), yes(state, action="decline")).json()["result"]["structuredContent"]
    assert done["status"] == "cancelled" and done["payment_id"] is None and done["balance_after"] is None
    assert balance(http, "A-2006") == before


# --- 3.4: the same key pays once ---------------------------------------------------------

def test_asking_again_with_the_same_key_returns_the_same_payment(http):
    k = key()
    state = first_round(http, payment(k))["requestState"]
    done = pay(http, payment(k), yes(state)).json()["result"]["structuredContent"]
    before = balance(http, "A-2006")
    again = pay(http, payment(k)).json()["result"]
    assert again["resultType"] == "complete"
    assert again["structuredContent"]["payment_id"] == done["payment_id"]
    assert balance(http, "A-2006") == before


def test_the_same_key_for_a_different_payment_is_refused(http):
    k = key()
    state = first_round(http, payment(k))["requestState"]
    pay(http, payment(k), yes(state))
    text = error_text(pay(http, payment(k, amount="2.00")))
    assert "This idempotency key was already used for a different payment." in text


def test_declining_with_a_key_already_used_for_another_payment_is_refused(http):
    # Two requests asked before either is answered, with one key: the first is paid, then the user
    # declines the second. The decline must not be answered with the first payment.
    k = key()
    first = first_round(http, payment(k))["requestState"]
    second = first_round(http, payment(k, amount="2.00"))["requestState"]
    assert pay(http, payment(k), yes(first)).json()["result"]["structuredContent"]["status"] == "completed"
    text = error_text(pay(http, payment(k, amount="2.00"), yes(second, action="decline")))
    assert "This idempotency key was already used for a different payment." in text


def test_keys_belong_to_a_customer(http, ada):
    # C-1004 pays with a key; C-1001 using the same key is a new request, not C-1004's payment.
    # C-1001 declines, so Section 2's numbers do not move.
    k = key()
    state = first_round(http, payment(k))["requestState"]
    pay(http, payment(k), yes(state))
    theirs = payment(k, customer_id="C-1001", from_account_id="A-2001", to_account_id="A-2002")
    before = balance(ada, "A-2001")
    state = first_round(ada, theirs)["requestState"]
    done = pay(ada, theirs, yes(state, action="decline")).json()["result"]["structuredContent"]
    assert done["status"] == "cancelled" and done["payment_id"] is None
    assert done["from_account_id"] == "A-2001"
    assert balance(ada, "A-2001") == before


# --- the state: caller, request, single use (CLAUDE.md section 4) ------------------------

def test_a_confirmation_for_another_request_is_refused(http):
    k = key()
    state = first_round(http, payment(k))["requestState"]
    status, code, message = rpc_error(pay(http, payment(k, amount="2.00"), yes(state)))
    assert (status, code, message) == (400, -32602, INVALID_STATE)


def test_a_made_up_state_is_refused(http):
    k = key()
    first_round(http, payment(k))
    status, code, message = rpc_error(pay(http, payment(k), yes("not-a-state")))
    assert (status, code, message) == (400, -32602, INVALID_STATE)


def test_a_retry_without_state_is_refused(http):
    k = key()
    first_round(http, payment(k))
    status, code, _ = rpc_error(pay(http, payment(k), {"inputResponses": yes("x")["inputResponses"]}))
    assert (status, code) == (400, -32602)


def test_the_same_confirmation_works_once(http):
    k = key()
    state = first_round(http, payment(k))["requestState"]
    assert pay(http, payment(k), yes(state)).json()["result"]["structuredContent"]["status"] == "completed"
    before = balance(http, "A-2006")
    status, code, message = rpc_error(pay(http, payment(k), yes(state)))
    assert (status, code, message) == (400, -32602, INVALID_STATE)
    assert balance(http, "A-2006") == before


def test_a_confirmation_resent_with_a_new_key_pays_nothing(http):
    k = key()
    state = first_round(http, payment(k))["requestState"]
    pay(http, payment(k), yes(state))
    before = balance(http, "A-2006")
    response = pay(http, payment(key()), yes(state))
    assert "error" in response.json()
    assert balance(http, "A-2006") == before


def test_concurrent_retries_with_one_key_pay_once(http):
    # 3.4 says the same key pays once "even when the retries arrive together": eight confirmed
    # retries for one payment, each with its own confirmation, sent at the same time.
    from concurrent.futures import ThreadPoolExecutor
    import httpx
    k = key()
    states = [first_round(http, payment(k))["requestState"] for _ in range(8)]
    before = balance(http, "A-2006")

    def confirm(state):
        with httpx.Client(base_url=str(http.base_url), timeout=15, auth=http.auth) as own:   # signed in too (s04)
            return pay(own, payment(k), yes(state)).json()

    with ThreadPoolExecutor(max_workers=8) as pool:
        replies = list(pool.map(confirm, states))
    ids = {r["result"]["structuredContent"]["payment_id"] for r in replies if "result" in r}
    assert len(ids) == 1, replies
    assert balance(http, "A-2006") == before - Decimal("1.00")
