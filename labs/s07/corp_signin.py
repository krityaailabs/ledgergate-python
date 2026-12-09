"""Lab s07 helper: sign in to LedgerGate through a company's own identity provider, like an MCP client would.

    uv run python labs/s07/corp_signin.py femi@tidewater.example           Femi signs in through Tidewater
    uv run python labs/s07/corp_signin.py femi@tidewater.example --pay     ... and asks for a payment
    uv run python labs/s07/corp_signin.py dara@example.com                 Dara signs in on the bank's own page
    uv run python labs/s07/corp_signin.py offboard femi                    Tidewater's administrator disables Femi
    uv run python labs/s07/corp_signin.py onboard femi                     ... and enables Femi again
    uv run python labs/s07/corp_signin.py reuse femi                       the token Femi got earlier, used again

What it does (MCP 2026-07-28, authorization):
  1. reads LedgerGate's metadata (RFC 9728) and its authorization server's metadata (RFC 8414);
  2. decides the home identity provider from the e-mail's domain (idp_hint_for, below);
  3. starts the authorization code flow with PKCE as client ledgergate-lab, with kc_idp_hint when there is one,
     and follows the redirects like a browser (Keycloak's cookies are marked Secure, so it keeps them by hand);
  4. signs in on the first login page: user name = the part before the @, password = <name>-local-only;
  5. checks iss (RFC 9207) and state, gets the token, and calls list_accounts (and make_payment with --pay).
It never prints a token; it saves the last one in .secrets/ for the "reuse" command. LEDGERGATE_URL sets the
server address (default: http://localhost:$LEDGERGATE_PORT, from .env, else 8080). The administrator commands use
KEYCLOAK_ADMIN_USER and KEYCLOAK_ADMIN_PASSWORD from .env. Test users exist only in this lab's realms.
"""

import base64
import hashlib
import html
import json
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sync import ROOT, claims_of, discover, setting

CLIENT_ID = "ledgergate-lab"
REDIRECT_URI = "http://127.0.0.1:8976/callback"
# The companies the bank knows: the domain of their staff's e-mail addresses, and the bank's alias for their
# identity provider. An administrator of the bank adds a company here; you do not need to change the map.
HOME_IDENTITY_PROVIDERS = {"tidewater.example": "tidewater"}


def idp_hint_for(email):
    """The alias of the identity provider this e-mail address belongs to, or None for the bank's own sign-in.

    LAB (section 7): the domain is the part after the LAST "@", in lower case, and it must be EQUAL to a domain
    in HOME_IDENTITY_PROVIDERS. "Ends with" is not enough: evil-tidewater.example is another company.
    """
    # TODO(lab s07): look the domain up in HOME_IDENTITY_PROVIDERS and return the alias. Return None otherwise.
    return


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def call(url, data=None, headers=None, body=None, method=None):
    """GET, POST a form (data) or POST raw bytes (body); returns status, headers and text, also for 3xx/4xx."""
    if data is not None:
        body = urlencode(data).encode()
    request = urllib.request.Request(url, data=body, headers=headers or {}, method=method)
    try:
        with OPENER.open(request, timeout=20) as reply:
            return reply.status, reply.headers, reply.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as reply:
        return reply.code, reply.headers, reply.read().decode("utf-8", "replace")
    except (urllib.error.URLError, OSError, ValueError) as error:
        sys.exit(f"Cannot reach {url}: {getattr(error, 'reason', error)}")


def page_error(page):
    """The error text a Keycloak login page shows, or None."""
    found = re.search(r'id="input-error"[^>]*>\s*(.*?)\s*</span>', page, re.DOTALL) or \
        re.search(r'kc-feedback-text"[^>]*>\s*(.*?)\s*</span>', page, re.DOTALL)
    return html.unescape(re.sub(r"<[^>]+>", "", found.group(1))).strip() if found else None


def browser_flow(url, username):
    """Follow redirects like a browser, with cookies kept by hand, and sign in on the first login page.

    Returns the final redirect to the client (the one that carries the code).
    """
    jar, data, posted = {}, None, False
    for _ in range(30):
        path = urlsplit(url).path
        cookie = "; ".join(f"{n}={v}" for (n, p), v in jar.items() if path.startswith(p))
        status, headers, page = call(url, data, {"Cookie": cookie})
        for line in headers.get_all("Set-Cookie") or []:
            parts = [x.strip() for x in line.split(";")]
            name, value = parts[0].split("=", 1)
            cookie_path = next((x[5:] for x in parts if x.lower().startswith("path=")), "/")
            if value:
                jar[(name, cookie_path)] = value
            else:
                jar.pop((name, cookie_path), None)
        data = None
        if status in (302, 303):
            url = urljoin(url, headers["Location"])
            if url.startswith(REDIRECT_URI):
                return url
            continue
        form = re.search(r'<form[^>]*action="([^"]+)"', page)
        if status == 200 and form and 'name="password"' in page:
            if posted:
                sys.exit(f"The sign-in page said: {page_error(page) or 'it asked for the password again'}")
            title = re.search(r"<title>(.*?)</title>", page, re.DOTALL)
            print("Sign-in page: " + (html.unescape(title.group(1)).strip() if title else "(no title)"))
            posted = True
            url, data = html.unescape(form.group(1)), {"username": username, "password": f"{username}-local-only"}
            continue
        sys.exit(f"Sign-in stopped on an unexpected page (HTTP {status}) at {path}")
    sys.exit("Sign-in: too many redirects")


def mcp(server_url, token, tool, arguments, extra=None, elicitation=False):
    meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
            "io.modelcontextprotocol/clientInfo": {"name": "lab-s07-corp-signin", "version": "1.0.0"},
            "io.modelcontextprotocol/clientCapabilities": {"elicitation": {"form": {}}} if elicitation else {}}
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
               "MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "tools/call", "Mcp-Name": tool,
               "Authorization": f"Bearer {token}"}
    params = {"name": tool, "arguments": arguments, "_meta": meta} | (extra or {})
    status, reply_headers, text = call(server_url + "/mcp", headers=headers, body=json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}).encode())
    return status, reply_headers, (json.loads(text) if text else {})


def server_url():
    return os.environ.get("LEDGERGATE_URL", f"http://localhost:{setting('LEDGERGATE_PORT', '8080')}").rstrip("/")


def list_accounts(token):
    customer = claims_of(token).get("customer_id")
    status, _, reply = mcp(server_url(), token, "list_accounts", {"customer_id": customer})
    print(f"tools/call list_accounts -> {status}")
    result = reply.get("result", {})
    if result.get("isError"):
        print("  tool error: " + " ".join(c.get("text", "") for c in result["content"]))
    for a in result.get("structuredContent", {}).get("accounts", []):
        print(f"  {a['account_id']} {a['type']} {a['balance']} {a['currency']}")


def sign_in(email, pay):
    base = server_url()
    resource, server = discover(base)
    issuer = server["issuer"]
    print(f"Authorization server: {issuer}")
    if "S256" not in server.get("code_challenge_methods_supported", []):
        sys.exit(f"{issuer} does not support PKCE with S256")
    alias = idp_hint_for(email)
    print(f"Home identity provider for {email}: " + (alias or "none (the bank's own sign-in page)"))

    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    query = {"response_type": "code", "client_id": CLIENT_ID, "redirect_uri": REDIRECT_URI,
             "scope": "ledgergate accounts:read payments:write", "state": secrets.token_urlsafe(16),
             "code_challenge": challenge, "code_challenge_method": "S256", "resource": resource["resource"]}
    if alias:
        query["kc_idp_hint"] = alias
    username = email.rsplit("@", 1)[0]
    callback = dict(parse_qsl(urlsplit(browser_flow(
        server["authorization_endpoint"] + "?" + urlencode(query), username)).query))
    if callback.get("iss") != issuer or callback.get("state") != query["state"]:
        sys.exit("Refused: the authorization response names another issuer or another state")
    if "error" in callback:
        sys.exit(f"The authorization server said {callback['error']}: {callback.get('error_description', '')}")
    status, _, body = call(server["token_endpoint"], {
        "grant_type": "authorization_code", "code": callback["code"], "redirect_uri": REDIRECT_URI,
        "client_id": CLIENT_ID, "code_verifier": verifier, "resource": resource["resource"]})
    print(f"POST {server['token_endpoint']} -> {status}")
    if status != 200:
        sys.exit(f"Token request failed (HTTP {status}): {body}")
    token = json.loads(body)["access_token"]
    claims = claims_of(token)
    print(f"Signed in as {email}: customer_id {claims.get('customer_id') or '(none)'}, scope {claims.get('scope')}")
    saved = ROOT / ".secrets" / f"last-token-{username}"
    saved.parent.mkdir(parents=True, exist_ok=True)
    saved.write_text(token, encoding="utf-8")

    list_accounts(token)
    if pay:
        arguments = {"customer_id": claims.get("customer_id"), "from_account_id": "A-2101",
                     "to_account_id": "A-2102", "amount": "25.00", "reference": "Lab s07",
                     "idempotency_key": f"s07-{secrets.token_hex(6)}"}
        status, headers, reply = mcp(base, token, "make_payment", arguments, elicitation=True)
        print(f"tools/call make_payment -> {status}")
        result = reply.get("result", {})
        if status == 403:
            fields = {k.lower(): v for k, v in re.findall(r'([A-Za-z_]+)="([^"]*)"', headers.get("WWW-Authenticate", ""))}
            print(f'  WWW-Authenticate: error={fields.get("error")}, scope="{fields.get("scope")}"')
        elif status == 200 and result.get("resultType") == "input_required":
            message = result["inputRequests"]["confirm"]["params"]["message"]
            print(f"  input-required: the bank asks {message} (not confirmed; no money moved)")


def admin_user(name):
    """A master-admin token and the id of a user of the tidewater realm: Tidewater's IT administrator at work."""
    keycloak = f"http://localhost:{setting('KEYCLOAK_PORT', '8180')}"
    status, _, body = call(keycloak + "/realms/master/protocol/openid-connect/token", {
        "grant_type": "password", "client_id": "admin-cli", "username": setting("KEYCLOAK_ADMIN_USER", "admin"),
        "password": setting("KEYCLOAK_ADMIN_PASSWORD")})
    if status != 200:
        sys.exit(f"The administrator could not sign in (HTTP {status}); is KEYCLOAK_ADMIN_PASSWORD set in .env?")
    auth = {"Authorization": "Bearer " + json.loads(body)["access_token"]}
    status, _, body = call(f"{keycloak}/admin/realms/tidewater/users?" + urlencode({"username": name, "exact": "true"}),
                           headers=auth)
    users = json.loads(body) if status == 200 else []
    if not users:
        sys.exit(f"No user {name} in the tidewater realm")
    return keycloak, auth, users[0]["id"]


def set_enabled(name, enabled):
    keycloak, auth, user_id = admin_user(name)
    status, _, _ = call(f"{keycloak}/admin/realms/tidewater/users/{user_id}", method="PUT",
                        body=json.dumps({"enabled": enabled}).encode(),
                        headers=auth | {"Content-Type": "application/json"})
    print(f"Tidewater's administrator {'enabled' if enabled else 'disabled'} {name} (HTTP {status})")


def reuse(name):
    saved = ROOT / ".secrets" / f"last-token-{name}"
    if not saved.exists():
        sys.exit(f"No saved token for {name}: sign in first")
    token = saved.read_text(encoding="utf-8").strip()
    claims, now = claims_of(token), int(time.time())
    print(f"Token issued {now - claims['iat']} s ago, expires in {claims['exp'] - now} s")
    if claims["exp"] <= now:
        status, _, _ = mcp(server_url(), token, "list_accounts", {"customer_id": claims.get("customer_id")})
        print(f"tools/call list_accounts -> {status}")
        print("The token has expired.")
        return
    list_accounts(token)


def main(argv):
    if len(argv) == 2 and argv[0] in ("offboard", "onboard"):
        set_enabled(argv[1], argv[0] == "onboard")
    elif len(argv) == 2 and argv[0] == "reuse":
        reuse(argv[1])
    elif len(argv) in (1, 2) and "@" in argv[0] and argv[1:] in ([], ["--pay"]):
        sign_in(argv[0], pay=len(argv) == 2)
    else:
        sys.exit("usage: corp_signin.py <email> [--pay] | offboard <user> | onboard <user> | reuse <user>")


if __name__ == "__main__":
    sys.stdout.reconfigure(line_buffering=True, encoding="utf-8")
    main(sys.argv[1:])
