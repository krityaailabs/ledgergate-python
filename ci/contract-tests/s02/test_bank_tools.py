"""Section 2: LedgerGate v0, the bank's account and transaction tools, checked over plain HTTP.

The data is the synthetic bank.json both tracks ship. Error texts are part of the contract: a model
reads them, so both tracks must say the same thing (work/s02/design.md).
"""

from conftest import call_tool, rpc

BANK_TOOLS = ("list_accounts", "get_account", "list_transactions")
UNKNOWN_CUSTOMER = "Unknown customer 'C-9999'. Customer ids look like C-1001."
UNKNOWN_ACCOUNT = "Unknown account 'A-9999'. Call list_accounts with the customer id to see their accounts."
BAD_LIMIT = "limit must be between 1 and 50."
BAD_CURSOR = "This cursor is not valid for this account. Start again without a cursor."


def result_of(response):
    assert response.status_code == 200, response.text
    return response.json()["result"]


def error_text(result):
    assert result["isError"] is True, result
    return " ".join(c["text"] for c in result["content"] if c["type"] == "text")


def tools_by_name(http):
    return {t["name"]: t for t in result_of(rpc(http, "tools/list"))["tools"]}


# --- server/tools: typed tools with output schemas (2.4, 2.5) -----------------------

def test_bank_tools_are_listed_with_input_and_output_schemas(http):
    tools = tools_by_name(http)
    for name in BANK_TOOLS:
        assert name in tools
        assert tools[name]["inputSchema"]["type"] == "object"
        assert tools[name]["outputSchema"]["type"] == "object"
        assert tools[name]["annotations"]["readOnlyHint"] is True


def test_account_schema_names_every_field(http):
    props = tools_by_name(http)["get_account"]["outputSchema"]["properties"]
    assert set(props) == {"account_id", "customer_id", "type", "currency", "balance", "status"}


def test_list_accounts_returns_the_customers_accounts(ada):      # Section 6: Ada's data is read as Ada
    result = result_of(call_tool(ada, "list_accounts", {"customer_id": "C-1001"}))
    assert result["isError"] is False
    assert result["structuredContent"] == {"accounts": [
        {"account_id": "A-2001", "type": "current", "currency": "GBP", "balance": "2997.82"},
        {"account_id": "A-2002", "type": "savings", "currency": "GBP", "balance": "8024.80"},
    ]}


def test_get_account_returns_a_typed_account(chen):              # A-2005 is Chen's
    result = result_of(call_tool(chen, "get_account", {"account_id": "A-2005"}))
    assert result["structuredContent"] == {
        "account_id": "A-2005", "customer_id": "C-1003", "type": "savings",
        "currency": "EUR", "balance": "14624.80", "status": "frozen",
    }


# --- server/tools: errors the model can recover from (2.6) --------------------------

def test_unknown_customer_says_what_ids_look_like(http):
    text = error_text(result_of(call_tool(http, "list_accounts", {"customer_id": "C-9999"})))
    assert UNKNOWN_CUSTOMER in text and text.count("Unknown customer") == 1


def test_unknown_account_points_to_list_accounts(http):
    text = error_text(result_of(call_tool(http, "get_account", {"account_id": "A-9999"})))
    assert UNKNOWN_ACCOUNT in text and text.count("Unknown account") == 1


def test_wrong_argument_type_is_a_tool_error_not_a_protocol_error(http):
    # server/tools, Error Handling: input validation errors are tool execution errors.
    error_text(result_of(call_tool(http, "get_account", {"account_id": 2001})))


def test_missing_argument_is_a_tool_error(http):
    error_text(result_of(call_tool(http, "get_account", {})))


def test_limit_out_of_range_is_a_tool_error(ada):
    for limit in (0, 51):
        text = error_text(result_of(call_tool(ada, "list_transactions",
                                              {"account_id": "A-2001", "limit": limit})))
        assert BAD_LIMIT in text


# --- pagination (2.7, lab 2.8) ------------------------------------------------------

def page(http, cursor=None, account_id="A-2001", limit=None):     # `http` is the client of the account's owner
    args = {"account_id": account_id}
    if cursor:
        args["cursor"] = cursor
    if limit:
        args["limit"] = limit
    result = result_of(call_tool(http, "list_transactions", args))
    assert result["isError"] is False, result
    return result["structuredContent"]


def test_pages_of_ten_cover_all_23_transactions_once(ada):
    sizes, ids, cursor = [], [], None
    while True:
        p = page(ada, cursor)
        sizes.append(len(p["transactions"]))
        ids += [t["transaction_id"] for t in p["transactions"]]
        cursor = p["next_cursor"]
        if cursor is None:
            break
    assert sizes == [10, 10, 3]
    assert len(set(ids)) == 23 and ids == sorted(ids, reverse=True)


def test_a_short_account_fits_one_page_with_no_cursor(bram):     # A-2003 is Bram's
    p = page(bram, account_id="A-2003")
    assert len(p["transactions"]) == 4 and p["next_cursor"] is None


def test_newest_transaction_matches_the_balance(ada):
    p = page(ada, limit=1)
    assert p["transactions"][0]["balance_after"] == "2997.82"


def test_a_cursor_for_another_account_is_refused(ada):
    cursor = page(ada)["next_cursor"]
    text = error_text(result_of(call_tool(ada, "list_transactions",
                                          {"account_id": "A-2002", "cursor": cursor})))
    assert BAD_CURSOR in text


def test_a_made_up_cursor_is_refused(ada):
    text = error_text(result_of(call_tool(ada, "list_transactions",
                                          {"account_id": "A-2001", "cursor": "not-a-cursor"})))
    assert BAD_CURSOR in text


def test_pages_follow_the_requested_limit(ada):
    # Review round 1, M2: a page size other than the default must be honoured.
    sizes, cursor = [], None
    while True:
        p = page(ada, cursor, limit=7)
        sizes.append(len(p["transactions"]))
        cursor = p["next_cursor"]
        if cursor is None:
            break
    assert sizes == [7, 7, 7, 2]


def cursor_for(position):
    import base64
    return base64.urlsafe_b64encode(f"A-2001:{position}".encode()).decode().rstrip("=")


def test_a_cursor_past_the_end_is_refused_the_same_way(ada):
    # Review round 1, M1: only cursors the server could have made are accepted.
    for position in (23, 2147483647, 4294967295):
        text = error_text(result_of(call_tool(ada, "list_transactions",
                                              {"account_id": "A-2001", "cursor": cursor_for(position)})))
        assert BAD_CURSOR in text and text.count("This cursor is not valid") == 1
