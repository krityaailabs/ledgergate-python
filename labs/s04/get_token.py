"""Lab s04 helper: sign in as a test user and print an access token.

    uv run python labs/s04/get_token.py dara              a token for LedgerGate
    uv run python labs/s04/get_token.py dara rewards      a token for another server (the bank's Rewards)

It does what an MCP client does, step by step, and plays the browser too:
  1. read LedgerGate's metadata (RFC 9728), check it is for LedgerGate ("resource"), and learn which
     authorization server issues its tokens;
  2. read that server's metadata, in the order the MCP spec gives; check its "issuer" and that it does PKCE;
  3. run the authorization code flow with PKCE (S256) and the "resource" parameter (RFC 8707);
  4. fill in Keycloak's login form with the user's test password (<user>-local-only), as you would in a browser;
  5. check "iss" in the redirect (RFC 9207) and swap the code for a token.
Standard library only. LEDGERGATE_URL sets the server address (default http://localhost:8080).
Test users and passwords exist only in this lab's Keycloak realm.
"""

import base64
import hashlib
import html
import json
import os
import re
import secrets
import sys
import urllib.error
import urllib.request
from urllib.parse import parse_qs, urlencode, urlsplit

REDIRECT_URI = "http://127.0.0.1:8976/callback"     # registered for the lab client; nothing listens there
CLIENT_ID = "ledgergate-lab"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None                                   # we read the redirect ourselves


OPENER = urllib.request.build_opener(NoRedirect)


def call(url, data=None, headers=None):
    """GET (or POST a form); returns status, headers and body, also for 3xx and 4xx answers."""
    body = urlencode(data).encode() if data is not None else None
    try:
        with OPENER.open(urllib.request.Request(url, data=body, headers=headers or {}), timeout=15) as reply:
            return reply.status, reply.headers, reply.read().decode()
    except urllib.error.HTTPError as reply:
        return reply.code, reply.headers, reply.read().decode()
    except (urllib.error.URLError, OSError, ValueError) as error:
        sys.exit(f"Cannot reach {url}: {getattr(error, 'reason', error)}")


def get_json(url):
    """The status and the JSON object, or None when the answer is not a 200 with a JSON object."""
    status, _, body = call(url)
    try:
        value = json.loads(body) if status == 200 else None
    except ValueError:
        return status, None                   # not JSON: the caller tries the next address or stops
    return status, (value if isinstance(value, dict) else None)


def main(user, scope=None):
    server_url = os.environ.get("LEDGERGATE_URL", "http://localhost:8080").rstrip("/")
    # 1. Who issues LedgerGate's tokens?
    status, resource = get_json(server_url + "/.well-known/oauth-protected-resource/mcp")
    if resource is None:
        sys.exit(f"No metadata at {server_url} (HTTP {status}); is LEDGERGATE_URL right?")
    if resource.get("resource") != server_url + "/mcp":          # RFC 9728 3.3: is it about this server?
        sys.exit(f"The metadata is for another resource: {resource.get('resource')}")
    servers = resource.get("authorization_servers")
    if not isinstance(servers, list) or not servers or not isinstance(servers[0], str):
        sys.exit("The metadata lists no authorization server")
    issuer = servers[0]
    # 2. Where are that server's endpoints? Try the spec's three addresses, in order.
    parts = urlsplit(issuer)
    origin, path = f"{parts.scheme}://{parts.netloc}", parts.path.rstrip("/")
    for url in (f"{origin}/.well-known/oauth-authorization-server{path}",
                f"{origin}/.well-known/openid-configuration{path}",
                f"{origin}{path}/.well-known/openid-configuration"):
        status, auth_server = get_json(url)
        if auth_server is not None:
            break
    if auth_server is None or auth_server.get("issuer") != issuer:
        sys.exit(f"No metadata for {issuer}, or it names another issuer")
    if "S256" not in auth_server.get("code_challenge_methods_supported", []):
        sys.exit(f"{issuer} does not support PKCE with S256")
    # 3. The authorization request, with PKCE and the resource we want a token for.
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    query = {"response_type": "code", "client_id": CLIENT_ID, "redirect_uri": REDIRECT_URI,
             "scope": scope or " ".join(resource.get("scopes_supported", [])), "state": state,
             "code_challenge": challenge, "code_challenge_method": "S256", "resource": resource["resource"]}
    status, headers, page = call(auth_server["authorization_endpoint"] + "?" + urlencode(query))
    form = re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', page)
    if form is None:                 # Keycloak redirects with an error instead, e.g. for an unknown scope
        error = parse_qs(urlsplit(headers.get("Location", "")).query).get("error_description")
        sys.exit(f"No login page (HTTP {status}): {error[0] if error else 'is Keycloak running with the lab realm?'}")
    # 4. The login form. Keycloak's cookies are marked Secure; on plain http we send them back by hand.
    cookies = "; ".join(c.split(";", 1)[0] for c in headers.get_all("Set-Cookie") or [])
    status, headers, _ = call(html.unescape(form.group(1)), {"username": user, "password": f"{user}-local-only"},
                              {"Cookie": cookies})
    if status != 302:
        sys.exit(f"Sign-in failed for {user} (HTTP {status})")
    callback = parse_qs(urlsplit(headers["Location"]).query)
    # 5. The answer must be ours (state) and from the issuer we chose (iss); then the code buys a token.
    if callback.get("state") != [state] or callback.get("iss") != [issuer]:
        sys.exit("The authorization response is not for this request")
    status, _, body = call(auth_server["token_endpoint"], {
        "grant_type": "authorization_code", "code": callback["code"][0], "redirect_uri": REDIRECT_URI,
        "client_id": CLIENT_ID, "code_verifier": verifier, "resource": resource["resource"]})
    if status != 200:
        sys.exit(f"Token request failed (HTTP {status}): {body}")
    print(json.loads(body)["access_token"])


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        sys.exit("usage: get_token.py <user> [scope]")
    main(*sys.argv[1:])
