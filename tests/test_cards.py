"""The Cards tool and its token exchange (Section 6.7): what LedgerGate sends, and what it says when Cards is down."""

from urllib.parse import parse_qs

from test_customers import run
from tokens import mint

from ledgergate import cards_client


def test_the_exchange_asks_for_a_cards_token_for_this_user_and_nothing_else() -> None:
    request = cards_client.exchange_request("the-users-token")
    form = {k: v[0] for k, v in parse_qs(request.data.decode()).items()}
    assert form["grant_type"] == "urn:ietf:params:oauth:grant-type:token-exchange"
    assert form["subject_token"] == "the-users-token"
    assert form["audience"] == "cards-api" and form["scope"] == "cards:read"
    assert form["client_id"] == "http://localhost:8080/mcp"          # LedgerGate's own address


def test_the_users_own_token_is_never_sent_to_cards(monkeypatch) -> None:
    sent = []
    monkeypatch.setattr(cards_client, "urlopen", lambda request, timeout: sent.append(request) or (_ for _ in ()).throw(OSError("down")))
    try:
        cards_client.fetch_cards("the-users-token")
    except cards_client.CardsUnavailable:
        pass
    assert [r.full_url for r in sent] == [cards_client.TOKEN_URL]    # the exchange failed: Cards was never called
    assert "Authorization" not in sent[0].headers


def test_when_cards_cannot_be_reached_the_tool_says_so_and_no_token_is_shown(lab_http) -> None:
    failed, text = run(lab_http, "list_cards", {})
    assert (failed, text) == (True, "The Cards service is unavailable. Try again later.")
    assert "eyJ" not in text


def test_list_cards_is_listed_read_only_with_no_arguments(lab_http) -> None:
    from test_scopes import send
    tools = {t["name"]: t for t in send(lab_http, mint(), method="tools/list").json()["result"]["tools"]}
    card = tools["list_cards"]
    assert card["title"] == "List your cards" and card["annotations"]["readOnlyHint"] is True
    assert card["inputSchema"].get("properties", {}) == {}
    assert set(card["outputSchema"]["properties"]) == {"cards"}
