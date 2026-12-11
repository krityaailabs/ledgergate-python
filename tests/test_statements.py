"""Release 1.0: get_statement gives one account's month, oldest first, with the totals."""

from test_customers import run


def test_a_statement_lists_the_months_transactions_oldest_first_with_the_totals(lab_http) -> None:
    failed, text = run(lab_http, "get_statement", {"account_id": "A-2006", "month": "2026-11"})
    assert not failed
    assert text.index("T-10040") < text.index("T-10043")
    assert '"money_in":"0.00"' in text.replace(" ", "") and '"money_out":"101.84"' in text.replace(" ", "")


def test_a_month_in_another_form_is_refused_with_the_form_to_use(lab_http) -> None:
    assert run(lab_http, "get_statement", {"account_id": "A-2006", "month": "Nov 2026"}) == (
        True, "month must look like 2026-11 (year, then month).")


def test_another_customers_statement_is_an_unknown_account(lab_http) -> None:
    # Dara (C-1004, the default token) asks for Ada's account A-2001: the answer an unknown account gets.
    unknown = "Unknown account '{}'. Call list_accounts with the customer id to see their accounts."
    assert run(lab_http, "get_statement", {"account_id": "A-2001", "month": "2026-11"}) == (
        True, unknown.format("A-2001"))
