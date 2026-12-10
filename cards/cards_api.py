"""The Cards API: a downstream service of the bank, not an MCP server. Section 6.

GET /cards answers with the cards of the customer named in the access token. It trusts a token only when the
authorization server says it is active, issued for this API (audience "cards-api") and carries the scope
"cards:read". It asks Keycloak by token introspection (RFC 7662), with its own client credentials.
Standard library only, so it runs on the plain Python image.
"""

import json
import logging
import os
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
CHALLENGE = 'Bearer error="invalid_token", error_description="This API accepts only tokens issued for it"'

logging.basicConfig(level=logging.INFO, format="%(levelname)s cards %(message)s")
log = logging.getLogger("cards")


def introspect(token: str) -> dict:
    body = urlencode({"token": token, "client_id": AUDIENCE, "client_secret": CLIENT_SECRET}).encode()
    request = Request(INTROSPECT_URL, data=body, method="POST",
                      headers={"Content-Type": "application/x-www-form-urlencoded"})
    # Keycloak in development mode names itself after the address it is called by. Inside compose we call it by
    # its service name, so we say which name the tokens carry. With one fixed name in production, drop this line.
    request.add_header("Host", urlsplit(ISSUER).netloc)
    with urlopen(request, timeout=5) as reply:
        return json.load(reply)


def accepted(claims: dict) -> bool:
    audience = claims.get("aud")
    audiences = audience if isinstance(audience, list) else [audience]
    return (claims.get("active") is True and AUDIENCE in audiences
            and SCOPE in claims.get("scope", "").split() and bool(claims.get("customer_id")))


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/healthz":
            return self.reply(200, {"status": "ok"})
        if self.path != "/cards":
            return self.reply(404, {"error": "not_found"})
        scheme, _, token = self.headers.get("Authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not token:
            return self.reply(401, None, {"WWW-Authenticate": "Bearer"})
        try:
            claims = introspect(token.strip())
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
