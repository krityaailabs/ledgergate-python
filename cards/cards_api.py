"""The Cards API: a downstream service of the bank, not an MCP server. Section 6.

GET /cards answers with the cards of the customer named in the access token. It trusts a token only when the
authorization server says it is active, issued for this API (audience "cards-api") and carries the scope
"cards:read". It asks Keycloak by token introspection (RFC 7662), with its own client credentials.
Standard library only, so it runs on the plain Python image.

Section 12: it joins LedgerGate's traces. It reads the W3C traceparent header, sends one SERVER span to the
OpenTelemetry Collector (OTLP, JSON over HTTP, written by hand: any service can speak OTLP), and passes the trace on
to Keycloak when it introspects. CARDS_FAULT makes it fail on purpose, for the lab's alerts: "error" answers
503 at once, "slow" answers after two seconds.
"""

import json
import logging
import os
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

AUDIENCE = "cards-api"
SCOPE = "cards:read"
ISSUER = os.environ["CARDS_AUTH_ISSUER"]                  # e.g. http://localhost:8180/realms/ledgergate
INTROSPECT_URL = os.environ["CARDS_INTROSPECT_URL"]       # e.g. http://keycloak:8080/realms/.../introspect
CLIENT_SECRET = os.environ["CARDS_API_SECRET"]
with open(os.path.join(os.path.dirname(__file__), "cards.json"), encoding="utf-8") as _file:
    CARDS = json.load(_file)["cards"]
OTLP_TRACES_URL = os.environ.get("CARDS_OTLP_TRACES_URL", "")       # e.g. http://collector:4318/v1/traces
FAULT = os.environ.get("CARDS_FAULT", "")                          # "", "error" or "slow" (lab s12)
SLOW_SECONDS = 2
TRACEPARENT = re.compile(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})$")
CHALLENGE = 'Bearer error="invalid_token", error_description="This API accepts only tokens issued for it"'

logging.basicConfig(level=logging.INFO, format="%(levelname)s cards %(message)s")
log = logging.getLogger("cards")


def parent_of(header: str | None) -> tuple[str, str, str] | None:
    """(trace id, parent span id, flags) from a W3C traceparent header, or None if it is absent or invalid."""
    match = TRACEPARENT.match((header or "").strip())
    if not match or match.group(1) == "0" * 32 or match.group(2) == "0" * 16:
        return None
    return match.group(1), match.group(2), match.group(3)


def export_span(trace_id: str, parent_id: str, span_id: str, start: int, end: int, status: int) -> None:
    """One SERVER span in OTLP/JSON, sent in the background. Telemetry must never slow or fail the answer."""
    if not OTLP_TRACES_URL:
        return
    attributes = {"http.request.method": "GET", "url.path": "/cards", "http.response.status_code": status}
    span = {"traceId": trace_id, "spanId": span_id, "parentSpanId": parent_id, "name": "GET /cards", "kind": 2,
            "startTimeUnixNano": str(start), "endTimeUnixNano": str(end),
            "attributes": [{"key": k, "value": {"intValue": str(v)} if isinstance(v, int) else {"stringValue": v}}
                           for k, v in attributes.items()],
            "status": {"code": 2} if status >= 500 else {}}
    body = {"resourceSpans": [{"resource": {"attributes": [
        {"key": "service.name", "value": {"stringValue": "cards-api"}}]},
        "scopeSpans": [{"scope": {"name": "cards"}, "spans": [span]}]}]}

    def send() -> None:
        try:
            urlopen(Request(OTLP_TRACES_URL, data=json.dumps(body).encode(), method="POST",
                            headers={"Content-Type": "application/json"}), timeout=5).close()
        except OSError as cause:
            log.warning("could not send a span: %s", cause)

    threading.Thread(target=send, daemon=True).start()


def introspect(token: str, traceparent: str | None = None) -> dict:
    body = urlencode({"token": token, "client_id": AUDIENCE, "client_secret": CLIENT_SECRET}).encode()
    request = Request(INTROSPECT_URL, data=body, method="POST",
                      headers={"Content-Type": "application/x-www-form-urlencoded"})
    # Keycloak in development mode names itself after the address it is called by. Inside compose we call it by
    # its service name, so we say which name the tokens carry. With one fixed name in production, drop this line.
    request.add_header("Host", urlsplit(ISSUER).netloc)
    if traceparent:
        request.add_header("traceparent", traceparent)      # Keycloak's span joins the same trace
    with urlopen(request, timeout=5) as reply:
        return json.load(reply)


def accepted(claims: dict) -> bool:
    audience = claims.get("aud")
    audiences = audience if isinstance(audience, list) else [audience]
    return (claims.get("active") is True and AUDIENCE in audiences
            and SCOPE in claims.get("scope", "").split() and bool(claims.get("customer_id")))


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        parent = parent_of(self.headers.get("traceparent")) if self.path == "/cards" else None
        self.span_id = secrets.token_hex(8)
        self.onward = f"00-{parent[0]}-{self.span_id}-{parent[2]}" if parent else None
        start = time.time_ns()
        self.status = 500
        try:
            self.answer()
        finally:
            if parent:
                export_span(parent[0], parent[1], self.span_id, start, time.time_ns(), self.status)

    def answer(self) -> None:
        if self.path == "/healthz":
            return self.reply(200, {"status": "ok"})
        if self.path != "/cards":
            return self.reply(404, {"error": "not_found"})
        scheme, _, token = self.headers.get("Authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not token:
            return self.reply(401, None, {"WWW-Authenticate": "Bearer"})
        if FAULT == "error":
            return self.reply(503, {"error": "temporarily_unavailable"})
        if FAULT == "slow":
            time.sleep(SLOW_SECONDS)
        try:
            claims = introspect(token.strip(), self.onward)
        except OSError as cause:
            log.error("introspection failed: %s", cause)
            return self.reply(503, {"error": "temporarily_unavailable"})
        if not accepted(claims):
            log.info("refused a token: active=%s aud=%s", claims.get("active"), claims.get("aud"))
            return self.reply(401, None, {"WWW-Authenticate": CHALLENGE})
        customer = claims["customer_id"]
        log.info("cards for %s, requested by client %s", customer, claims.get("azp"))
        self.reply(200, {"customer_id": customer,
                         "cards": [c for c in CARDS if c["customer_id"] == customer]})

    def reply(self, status: int, body: dict | None, headers: dict | None = None) -> None:
        data = b"" if body is None else json.dumps(body, separators=(",", ":")).encode()
        self.status = status
        self.send_response(status)
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        if body is not None:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args) -> None:      # one line per request is enough, from the handler above
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8090), Handler).serve_forever()
