"""Calling the Cards API for the signed-in user, with a token LedgerGate gets by token exchange (RFC 8693).

The user's token was issued for LedgerGate. The Cards API accepts only tokens issued for it, and LedgerGate
must not pass the user's token on (MCP authorization: no token passthrough). So LedgerGate asks Keycloak to
exchange it for a new token: same user, audience "cards-api", the one scope "cards:read".
"""

import asyncio
import json
import logging
import os
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from ledgergate import settings
from ledgergate.auth import ISSUER, RESOURCE

log = logging.getLogger("ledgergate.cards")

TOKEN_URL = os.environ.get("LEDGERGATE_TOKEN_URL", f"{ISSUER}/protocol/openid-connect/token")
CARDS_URL = os.environ.get("LEDGERGATE_CARDS_URL", "http://localhost:8190/cards")
EXCHANGE_SECRET = settings.secret("LEDGERGATE_EXCHANGE_SECRET")   # Section 10: or the file exchange-secret
ACCESS_TOKEN = "urn:ietf:params:oauth:token-type:access_token"
TIMEOUT_SECONDS = 5


class CardsUnavailable(Exception):
    """The exchange or the Cards API said no, or could not be reached. The reason is in the log."""


def exchange_request(user_token: str) -> Request:
    """RFC 8693 2.1. LedgerGate's client ID is its own address (the one in the user's token audience), so the
    credentials go in the form body: a client ID with colons cannot be put in HTTP Basic as it is."""
    form = urlencode({
        "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
        "subject_token": user_token, "subject_token_type": ACCESS_TOKEN,
        "requested_token_type": ACCESS_TOKEN, "audience": "cards-api", "scope": "cards:read",
        "client_id": RESOURCE, "client_secret": EXCHANGE_SECRET}).encode()
    request = Request(TOKEN_URL, data=form, method="POST",
                      headers={"Content-Type": "application/x-www-form-urlencoded"})
    # Keycloak in development mode names itself after the address it is called by, and the tokens carry the name
    # clients use. Inside compose we call it by its service name, so we say which name the tokens carry.
    # With one fixed name in production, this line goes away.
    if urlsplit(TOKEN_URL).netloc != urlsplit(ISSUER).netloc:
        request.add_header("Host", urlsplit(ISSUER).netloc)
    return request


def fetch_cards(user_token: str) -> list[dict]:
    try:
        with urlopen(exchange_request(user_token), timeout=TIMEOUT_SECONDS) as reply:
            exchanged = json.load(reply)["access_token"]
        request = Request(CARDS_URL, headers={"Authorization": f"Bearer {exchanged}"})
        with urlopen(request, timeout=TIMEOUT_SECONDS) as reply:
            return json.load(reply)["cards"]
    except Exception as cause:        # HTTP errors, no network, bad JSON: all the same to the caller
        log.error("The Cards service could not be used: %s", cause)      # the reason, never a token
        raise CardsUnavailable from cause


async def cards_for(user_token: str) -> list[dict]:
    return await asyncio.to_thread(fetch_cards, user_token)    # the calls block
