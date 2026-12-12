"""Calling the Cards API for the signed-in user, with a token LedgerGate gets by token exchange (RFC 8693).

The user's token was issued for LedgerGate. The Cards API accepts only tokens issued for it, and LedgerGate
must not pass the user's token on (MCP authorization: no token passthrough). So LedgerGate asks Keycloak to
exchange it for a new token: same user, audience "cards-api", the one scope "cards:read".
"""

import asyncio
import json
import logging
import os
import urllib.error
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from opentelemetry import propagate, trace
from opentelemetry.trace import SpanKind, Status, StatusCode

from ledgergate import settings
from ledgergate.auth import ISSUER, RESOURCE

log = logging.getLogger("ledgergate.cards")

TOKEN_URL = os.environ.get("LEDGERGATE_TOKEN_URL", f"{ISSUER}/protocol/openid-connect/token")
CARDS_URL = os.environ.get("LEDGERGATE_CARDS_URL", "http://localhost:8190/cards")
EXCHANGE_SECRET = settings.secret("LEDGERGATE_EXCHANGE_SECRET")   # Section 10: or the file exchange-secret
ACCESS_TOKEN = "urn:ietf:params:oauth:token-type:access_token"
TIMEOUT_SECONDS = 5


_tracer = trace.get_tracer("ledgergate")


def _send(request: Request) -> dict:
    """Section 12.6: one CLIENT span per outbound call, and its trace context in the traceparent header, so the
    service called (Keycloak, the Cards API) can join the same trace. No token or body goes on the span."""
    method, address = request.get_method(), urlsplit(request.full_url)
    # Named as the HTTP conventions ask: the method, then the path (both from a small, fixed set).
    # The exception's type goes on the span, never its message (a message could carry data): no exception event.
    with _tracer.start_as_current_span(f"{method} {address.path}", kind=SpanKind.CLIENT, attributes={
            "http.request.method": method, "server.address": address.hostname, "url.path": address.path},
            record_exception=False, set_status_on_exception=False) as span:
        carrier: dict[str, str] = {}
        propagate.inject(carrier)              # traceparent (and tracestate) for the current span
        for header, value in carrier.items():
            request.add_header(header, value)
        try:
            with urlopen(request, timeout=TIMEOUT_SECONDS) as reply:
                span.set_attribute("http.response.status_code", reply.status)
                return json.load(reply)
        except urllib.error.HTTPError as answered:     # an answer, but not a 2xx: its status, as on the Java track
            span.set_attribute("http.response.status_code", answered.code)
            span.set_attribute("error.type", str(answered.code))     # HTTP conventions: the status code as text
            span.set_status(Status(StatusCode.ERROR))
            raise
        except Exception as cause:
            span.set_attribute("error.type", type(cause).__qualname__)
            span.set_status(Status(StatusCode.ERROR))
            raise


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
        exchanged = _send(exchange_request(user_token))["access_token"]
        request = Request(CARDS_URL, headers={"Authorization": f"Bearer {exchanged}"})
        return _send(request)["cards"]
    except Exception as cause:        # HTTP errors, no network, bad JSON: all the same to the caller
        log.error("The Cards service could not be used: %s", cause)      # the reason, never a token
        raise CardsUnavailable from cause


async def cards_for(user_token: str) -> list[dict]:
    return await asyncio.to_thread(fetch_cards, user_token)    # the calls block
