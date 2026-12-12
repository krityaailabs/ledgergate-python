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


# Final pass (S06-B3): after a good exchange, Cards receives the exchanged token, never the user's own.
def test_cards_receives_the_exchanged_token(monkeypatch) -> None:
    import io
    import json

    class Reply(io.BytesIO):
        status = 200

    answers = [{"access_token": "the-exchanged-token"}, {"cards": []}]
    sent = []

    def fake_urlopen(request, timeout):
        sent.append(request)
        return Reply(json.dumps(answers[len(sent) - 1]).encode())

    monkeypatch.setattr(cards_client, "urlopen", fake_urlopen)
    assert cards_client.fetch_cards("the-users-token") == []
    assert [r.full_url for r in sent] == [cards_client.TOKEN_URL, cards_client.CARDS_URL]
    assert sent[1].get_header("Authorization") == "Bearer the-exchanged-token"
    assert "the-users-token" not in str(sent[1].headers)
