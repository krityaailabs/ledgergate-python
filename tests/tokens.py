"""Test tokens. A key made here stands in for Keycloak's: a small local web server publishes its public
half as a key set, the server fetches it like Keycloak's, and mint() signs tokens with the private half."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

ISSUER = "http://localhost:8180/realms/ledgergate"
RESOURCE = "http://localhost:8080/mcp"
DARA = "0d000000-0000-4000-8000-000000001004"     # the realm's user for customer C-1004
ADA = "0d000000-0000-4000-8000-000000001001"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)   # nobody published this one
KID = "test-key"


def publish_keys() -> str:
    """Serve the key set on a free local port, for the whole test run, and return its address."""
    jwk = jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key(), as_dict=True) | {
        "kid": KID, "use": "sig", "alg": "RS256"}
    body = json.dumps({"keys": [jwk]}).encode()

    class KeySet(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), KeySet)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_port}/certs"


def mint(key=KEY, kid=KID, algorithm="RS256", **claims) -> str:
    """A token like Keycloak's for LedgerGate. Pass a claim to change it, or None to leave it out."""
    now = int(time.time())
    body = {"iss": ISSUER, "aud": RESOURCE, "sub": DARA, "azp": "ledgergate-lab", "scope": "ledgergate accounts:read payments:write",
            "customer_id": "C-1004", "iat": now, "exp": now + 300}
    body.update(claims)
    body = {k: v for k, v in body.items() if v is not None}
    return jwt.encode(body, key, algorithm=algorithm, headers={"kid": kid})
