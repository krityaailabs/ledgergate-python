"""Per-customer data (Section 6.6): a tool answers for the signed-in customer, whose id is in the token."""

import pytest
from test_scopes import ARGS, send
from tokens import ADA, mint

UNKNOWN_CUSTOMER = "Unknown customer '{}'. Customer ids look like C-1001."
UNKNOWN_ACCOUNT = "Unknown account '{}'. Call list_accounts with the customer id to see their accounts."


def run(http, tool, arguments, **claims):
    reply = send(http, mint(**claims), name=tool, arguments=arguments)
    assert reply.status_code == 200, reply.text
    result = reply.json()["result"]
    text = " ".join(c["text"] for c in result["content"])
    return result["isError"], text.removeprefix(f"Error executing tool {tool}: ")     # the SDK's prefix


def test_another_customers_id_gets_the_answer_an_unknown_id_gets(lab_http) -> None:
    assert run(lab_http, "list_accounts", {"customer_id": "C-1001"}) == (True, UNKNOWN_CUSTOMER.format("C-1001"))
    assert run(lab_http, "list_accounts", {"customer_id": "C-9999"}) == (True, UNKNOWN_CUSTOMER.format("C-9999"))


def test_her_own_customer_id_works(lab_http) -> None:
    failed, text = run(lab_http, "list_accounts", {"customer_id": "C-1004"})
    assert not failed and "A-2006" in text and "A-2001" not in text


def test_another_customers_account_is_unknown(lab_http) -> None:
    assert run(lab_http, "get_account", {"account_id": "A-2001"}) == (True, UNKNOWN_ACCOUNT.format("A-2001"))
    assert run(lab_http, "get_account", {"account_id": "A-9999"}) == (True, UNKNOWN_ACCOUNT.format("A-9999"))
    assert not run(lab_http, "get_account", {"account_id": "A-2006"})[0]


def test_ada_sees_her_account_and_dara_does_not_see_it(lab_http) -> None:
    assert not run(lab_http, "get_account", {"account_id": "A-2001"}, sub=ADA, customer_id="C-1001")[0]


@pytest.mark.parametrize("tool", ["list_accounts", "get_account"])
def test_a_token_with_no_customer_is_not_linked_to_the_bank(lab_http, tool) -> None:
    assert run(lab_http, tool, ARGS[tool], customer_id=None) == (True, "This sign-in is not linked to a bank customer.")


def test_a_payment_for_another_customer_is_an_unknown_customer(lab_http) -> None:
    pay = ARGS["make_payment"] | {"customer_id": "C-1001"}
    assert run(lab_http, "make_payment", pay) == (True, UNKNOWN_CUSTOMER.format("C-1001"))


def test_a_payment_from_another_customers_account_is_refused(lab_http) -> None:
    pay = ARGS["make_payment"] | {"from_account_id": "A-2001"}
    assert run(lab_http, "make_payment", pay) == (True, "Account 'A-2001' does not belong to customer 'C-1004'.")


# Final pass (S02-B5): limit is a JSON integer; a string "5" is refused as on the Java track, not converted.
def test_a_limit_sent_as_a_string_is_refused(lab_http) -> None:
    assert run(lab_http, "list_transactions", {"account_id": "A-2006", "limit": 5})[0] is False
    assert run(lab_http, "list_transactions", {"account_id": "A-2006", "limit": "5"})[0] is True
