"""Lab s07 helper: a machine client calls LedgerGate with no user, using the client credentials grant.

    uv run python labs/s07/sync.py                          the company's ledger sync, signed with a private key
    uv run python labs/s07/sync.py --client bank-reconciler the bank's own job, with a client secret

What it does (MCP 2026-07-28, client credentials extension):
  1. makes a key pair the first time and publishes the public half (a JWKS file) on the client's website;
  2. reads LedgerGate's metadata (RFC 9728) and its authorization server's metadata (RFC 8414);
  3. signs a short-lived assertion (private_key_jwt, audience = the issuer) or takes the client secret;
  4. asks the token endpoint for a token with the client credentials grant, and for LedgerGate as the resource;
  5. calls server/discover, a read tool, and a payment, which this client is not allowed to make.
It never prints a token. LEDGERGATE_URL sets the server address (default: http://localhost:$LEDGERGATE_PORT, from
.env, else 8080). BANK_RECONCILER_SECRET comes from the environment or .env. Test values only.
"""

import argparse
import base64
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

ROOT = Path(__file__).resolve().parent.parent.parent
SYNC_CLIENT = "tidewater-ledger-sync"
KEY_FILE = ROOT / ".secrets" / f"{SYNC_CLIENT}.pem"
JWKS_FILE = ROOT / "client-site" / "jwks" / f"{SYNC_CLIENT}.json"
JWKS_URL = f"http://client-site/jwks/{SYNC_CLIENT}.json"
ASSERTION_SECONDS = 60
ASSERTION_TYPE = "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"


def env_file() -> dict[str, str]:
    """KEY=value lines of .env, if there is one."""
    values = {}
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip()
    return values


def setting(name: str, default: str = "") -> str:
    return os.environ.get(name) or env_file().get(name, default)


def call(url, data=None, headers=None, body=None):
    """GET, POST a form (data) or POST raw bytes (body); returns status, headers and text, also for 4xx."""
    if data is not None:
        body = urlencode(data).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=headers or {}), timeout=15) as r:
            return r.status, r.headers, r.read().decode()
    except urllib.error.HTTPError as reply:
        return reply.code, reply.headers, reply.read().decode()
    except (urllib.error.URLError, OSError, ValueError) as error:
        sys.exit(f"Cannot reach {url}: {getattr(error, 'reason', error)}")


def b64url(number: int) -> str:
    raw = number.to_bytes((number.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def load_or_make_key():
    """Step 1: the private key stays in .secrets/; the public half goes to the client's website as a JWKS."""
    if not KEY_FILE.exists():
        KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        KEY_FILE.write_bytes(key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        print("Made a new key pair; the private key stays in .secrets/")
    key = serialization.load_pem_private_key(KEY_FILE.read_bytes(), password=None)
    numbers = key.public_key().public_numbers()
    # RFC 7638: the key's name is the SHA-256 of its required members in a fixed order.
    members = json.dumps({"e": b64url(numbers.e), "kty": "RSA", "n": b64url(numbers.n)},
                         separators=(",", ":"), sort_keys=True)
    kid = base64.urlsafe_b64encode(hashlib.sha256(members.encode()).digest()).rstrip(b"=").decode()
    jwk = {"kty": "RSA", "kid": kid, "use": "sig", "alg": "RS256", "n": b64url(numbers.n), "e": b64url(numbers.e)}
    JWKS_FILE.parent.mkdir(parents=True, exist_ok=True)
    JWKS_FILE.write_text(json.dumps({"keys": [jwk]}, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"Public key published at {JWKS_URL} (kid {kid[:8]}…)")
    return key, kid


def parsed(status, body, what):
    """The JSON in an answer, or one line with the status and the start of the body (no traceback)."""
    try:
        return json.loads(body) if body else {}
    except ValueError:
        sys.exit(f"{what}: HTTP {status}, not JSON: {body[:200]}")


def get_json(url):
    status, _, body = call(url)
    if status != 200:
        sys.exit(f"No metadata at {url} (HTTP {status})")
    return parsed(status, body, url)


def discover(server_url):
    """Step 2: LedgerGate's metadata, then its authorization server's."""
    resource = get_json(f"{server_url}/.well-known/oauth-protected-resource/mcp")
    if resource.get("resource") != server_url + "/mcp":
        sys.exit(f"The metadata is for another resource: {resource.get('resource')}")
    issuer = resource["authorization_servers"][0]
    parts = urlsplit(issuer)
    origin, path = f"{parts.scheme}://{parts.netloc}", parts.path.rstrip("/")
    for url in (f"{origin}/.well-known/oauth-authorization-server{path}",
                f"{origin}/.well-known/openid-configuration{path}",
                f"{origin}{path}/.well-known/openid-configuration"):
        status, _, body = call(url)
        if status == 200:
            server = parsed(status, body, url)
            if server.get("issuer") != issuer:
                sys.exit(f"{issuer}: the metadata names another issuer")
            return resource, server
    sys.exit(f"No authorization server metadata for {issuer}")


def claims_of(token):
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


def mcp(server_url, token, method, name=None, arguments=None):
    meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
            "io.modelcontextprotocol/clientInfo": {"name": "lab-s07-sync", "version": "1.0.0"},
            "io.modelcontextprotocol/clientCapabilities": {}}
    params = {"_meta": meta} | ({"name": name, "arguments": arguments} if name else {})
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
               "MCP-Protocol-Version": "2026-07-28", "Mcp-Method": method, "Authorization": f"Bearer {token}"}
    if name:
        headers["Mcp-Name"] = name
    status, reply_headers, text = call(server_url + "/mcp", headers=headers, body=json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode())
    return status, reply_headers, parsed(status, text, f"{method} {name or ''}".strip())


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--client", choices=[SYNC_CLIENT, "bank-reconciler"], default=SYNC_CLIENT)
    client_id = parser.parse_args().client
    by_key = client_id == SYNC_CLIENT
    port = setting("LEDGERGATE_PORT", "8080")
    server_url = os.environ.get("LEDGERGATE_URL", f"http://localhost:{port}").rstrip("/")

    if by_key:
        key, kid = load_or_make_key()
    resource, server = discover(server_url)
    issuer = server["issuer"]
    print(f"Authorization server: {issuer}")
    if "private_key_jwt" not in server.get("token_endpoint_auth_methods_supported", []):
        sys.exit(f"{issuer} does not list private_key_jwt in token_endpoint_auth_methods_supported")
    print("It accepts private_key_jwt: yes")

    form = {"grant_type": "client_credentials", "resource": resource["resource"],
            "scope": "ledgergate accounts:read"}
    if by_key:
        now = int(time.time())
        # RFC 10070: the audience is the issuer, not the token endpoint.
        assertion = jwt.encode({"iss": client_id, "sub": client_id, "aud": issuer, "jti": str(uuid.uuid4()),
                                "iat": now, "exp": now + ASSERTION_SECONDS}, key, algorithm="RS256",
                               headers={"kid": kid})
        print(f"Client assertion: iss=sub={client_id}, aud={issuer}, expires in {ASSERTION_SECONDS} s")
        form |= {"client_assertion_type": ASSERTION_TYPE, "client_assertion": assertion}
    else:
        secret = setting("BANK_RECONCILER_SECRET")
        if not secret:
            sys.exit("BANK_RECONCILER_SECRET is not set (copy .env.example to .env)")
        print("Client secret: sent in the request body (client_secret_post)")
        form |= {"client_id": client_id, "client_secret": secret}
    status, _, body = call(server["token_endpoint"], form)
    print(f"POST {server['token_endpoint']} -> {status}")
    if status != 200:
        sys.exit(f"Token request failed (HTTP {status}): {body}")
    token = parsed(status, body, server["token_endpoint"])["access_token"]
    claims = claims_of(token)
    audience = claims.get("aud")
    audience = ",".join(audience) if isinstance(audience, list) else audience
    print(f"Token for client {claims.get('azp')}: sub {claims.get('sub')}, aud {audience}, "
          f"scope {claims.get('scope')}, customer_id {claims.get('customer_id') or '(none)'}")

    status, _, reply = mcp(server_url, token, "server/discover")
    extensions = reply.get("result", {}).get("capabilities", {}).get("extensions", {})
    print(f"server/discover -> {status}; extensions: {', '.join(extensions)}")

    if by_key:
        status, _, reply = mcp(server_url, token, "tools/call", "list_transactions", {"account_id": "A-2101"})
        print(f"tools/call list_transactions A-2101 -> {status}")
    else:
        status, _, reply = mcp(server_url, token, "tools/call", "list_accounts", {"customer_id": "C-2001"})
        print(f"tools/call list_accounts C-2001 -> {status}")
    result = reply.get("result", {})
    if result.get("isError"):
        print("  tool error: " + " ".join(c.get("text", "") for c in result["content"]))
    elif by_key:
        for t in result.get("structuredContent", {}).get("transactions", []):
            print(f"  {t['booked_on']} {t['description']} {t['amount']} {t['currency']}")
    if not by_key:
        return

    pay = {"customer_id": "C-2001", "from_account_id": "A-2101", "to_account_id": "A-2102", "amount": "25.00",
           "reference": "test", "idempotency_key": f"s07-{uuid.uuid4().hex[:12]}"}
    status, headers, _ = mcp(server_url, token, "tools/call", "make_payment", pay)
    print(f"tools/call make_payment -> {status}")
    if status == 403:
        fields = {k.lower(): v for k, v in re.findall(r'([A-Za-z_]+)="([^"]*)"', headers.get("WWW-Authenticate", ""))}
        print(f'  WWW-Authenticate: error={fields.get("error")}, scope="{fields.get("scope")}"')
    # No step-up: a machine has no user to ask.
    print("No payment: this client is not allowed the payments scope.")


if __name__ == "__main__":
    sys.stdout.reconfigure(line_buffering=True, encoding="utf-8")
    main()
