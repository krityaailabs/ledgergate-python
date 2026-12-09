"""Lab s06 helper: call one LedgerGate tool as a test user, and step up when the server asks for more scope.

    uv run python labs/s06/connect.py                              Dara lists her accounts
    uv run python labs/s06/connect.py --tool make_payment          a payment: first a 403, then a step-up
    uv run python labs/s06/connect.py --user ada --tool get_account --args '{"account_id": "A-2001"}'
    uv run python labs/s06/connect.py --tool make_payment --replay-as ada
                                                                   Ada sends Dara's confirmation (rejected)
    uv run python labs/s06/connect.py --tool make_payment --replay-without-scope
                                                                   Dara retries without payments:write (rejected)

Options: --user (ada, bram, chen, dara; default dara), --tool, --args (JSON), --scope (the scopes to start with;
default: the scope in the server's 401 challenge), --replay-as USER, --replay-without-scope.

What it does, like an MCP client (MCP 2026-07-28, authorization):
  1. call the tool with no token; the 401 challenge names the metadata and the scope to start with;
  2. read the server's metadata (RFC 9728) and its authorization server's metadata (RFC 8414);
  3. sign in as the user (authorization code flow, PKCE S256, "resource") with the scopes it chose;
  4. call the tool. On a 403 "insufficient_scope": take the scope from the challenge, ask for the union of what
     it asked for before and what the challenge names, sign in again and retry (at most 2 step-ups);
  5. answer a payment's confirmation question with accept.
It prints one line per HTTP step with the status and the WWW-Authenticate header when there is one. It never prints
a token. Standard library only. LEDGERGATE_URL sets the server address (default http://localhost:8080).
Test users and passwords exist only in this lab's Keycloak realm.
"""

import argparse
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
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

CLIENT_ID = "ledgergate-lab"                       # the bank's own client, set up in Keycloak by an admin
REDIRECT_URI = "http://127.0.0.1:8976/callback"    # in the client's registration; nothing listens there
MAX_STEP_UPS = 2                                   # the spec: retry a few times at most
# Each test user's customer, and a payment between two of that customer's accounts.
USERS = {
    "ada": ("C-1001", "A-2001", "A-2002"), "bram": ("C-1002", "A-2003", "A-2001"),
    "chen": ("C-1003", "A-2004", "A-2001"), "dara": ("C-1004", "A-2006", "A-2007"),
}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None                                   # we read every redirect ourselves


OPENER = urllib.request.build_opener(NoRedirect)


def call(url, data=None, headers=None, body=None):
    """GET, POST a form (data) or POST raw bytes (body); returns status, headers and text, also for 3xx/4xx."""
    if data is not None:
        body = urlencode(data).encode()
    try:
        with OPENER.open(urllib.request.Request(url, data=body, headers=headers or {}), timeout=15) as reply:
            return reply.status, reply.headers, reply.read().decode()
    except urllib.error.HTTPError as reply:
        return reply.code, reply.headers, reply.read().decode()
    except (urllib.error.URLError, OSError, ValueError) as error:
        sys.exit(f"Cannot reach {url}: {getattr(error, 'reason', error)}")


def challenge_params(header):
    """The parameters of a Bearer WWW-Authenticate header as a dict."""
    return {k.lower(): v for k, v in re.findall(r'([A-Za-z_]+)="([^"]*)"', header or "")}


def get_json(url):
    status, _, body = call(url)
    print(f"GET {url} -> {status}")
    return json.loads(body) if status == 200 else sys.exit(f"No metadata at {url} (HTTP {status})")


def discover(resource_metadata_url, mcp_url):
    resource = get_json(resource_metadata_url)
    if resource.get("resource") != mcp_url:                      # RFC 9728 3.3: is it about this server?
        sys.exit(f"The metadata is for another resource: {resource.get('resource')}")
    issuer = resource["authorization_servers"][0]
    parts = urlsplit(issuer)
    origin, path = f"{parts.scheme}://{parts.netloc}", parts.path.rstrip("/")
    for url in (f"{origin}/.well-known/oauth-authorization-server{path}",
                f"{origin}/.well-known/openid-configuration{path}",
                f"{origin}{path}/.well-known/openid-configuration"):
        status, _, body = call(url)
        if status == 200:
            print(f"GET {url} -> {status}")
            server = json.loads(body)
            if server.get("issuer") != issuer or "S256" not in server.get("code_challenge_methods_supported", []):
                sys.exit(f"{issuer}: metadata names another issuer, or no PKCE with S256")
            return resource, server
    sys.exit(f"No authorization server metadata for {issuer}")


def sign_in(resource, server, user, scope):
    """Authorization code flow with PKCE for one test user; returns the access token."""
    verifier = secrets.token_urlsafe(48)
    code_challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    query = {"response_type": "code", "client_id": CLIENT_ID, "redirect_uri": REDIRECT_URI, "scope": scope,
             "state": secrets.token_urlsafe(16), "code_challenge": code_challenge,
             "code_challenge_method": "S256", "resource": resource["resource"]}
    url = server["authorization_endpoint"] + "?" + urlencode(query)
    status, headers, page = call(url)
    form = re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', page)
    if form is None:
        sys.exit(f"No login page (HTTP {status}); is Keycloak running?")
    # Keycloak's cookies are marked Secure; on plain http we send them back by hand.
    cookies = "; ".join(c.split(";", 1)[0] for c in headers.get_all("Set-Cookie") or [])
    status, headers, _ = call(html.unescape(form.group(1)), {"username": user, "password": f"{user}-local-only"},
                              {"Cookie": cookies})
    if status != 302:
        sys.exit(f"Sign-in failed for {user} (HTTP {status})")
    callback = {k: v[0] for k, v in parse_qs(urlsplit(urljoin(url, headers["Location"])).query).items()}
    if callback.get("iss") != server["issuer"] or callback.get("state") != query["state"]:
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
    payload = token.split(".")[1]
    granted = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))).get("scope", "")
    print(f"Signed in as {user} with scope: {granted}")
    return token


class Client:
    """One signed-in user, the scopes asked for so far, and the calls made with the token."""

    def __init__(self, server_url, resource, server, user):
        self.mcp_url, self.resource, self.server, self.user = server_url + "/mcp", resource, server, user
        self.scopes: list[str] = []
        self.token = None

    def sign_in(self, scopes):
        self.scopes = list(dict.fromkeys(scopes))
        self.token = sign_in(self.resource, self.server, self.user, " ".join(self.scopes))

    def post(self, tool, arguments, extra=None, label=""):
        meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
                "io.modelcontextprotocol/clientInfo": {"name": "lab-s06-connect", "version": "1.0.0"},
                "io.modelcontextprotocol/clientCapabilities": {"elicitation": {"form": {}}}}
        params = {"name": tool, "arguments": arguments, "_meta": meta} | (extra or {})
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                   "MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "tools/call", "Mcp-Name": tool}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        status, reply_headers, text = call(self.mcp_url, headers=headers, body=json.dumps(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}).encode())
        wa = reply_headers.get("WWW-Authenticate")
        print(f"POST /mcp tools/call {tool}{label} -> {status}" + (f"  WWW-Authenticate: {wa}" if wa else ""))
        return status, challenge_params(wa), (json.loads(text) if text else {})

    def call_with_step_up(self, tool, arguments, extra=None, label=""):
        """The step-up loop: on 403 insufficient_scope, ask for the union and try again (at most twice)."""
        for attempt in range(MAX_STEP_UPS + 1):
            status, params, body = self.post(tool, arguments, extra, label)
            if status != 403 or params.get("error") != "insufficient_scope":
                return status, params, body
            if attempt == MAX_STEP_UPS:
                sys.exit(f"Still 403 after {MAX_STEP_UPS} step-ups: giving up")
            needed = params.get("scope", "").split()
            wanted = list(dict.fromkeys(self.scopes + needed))
            print(f"Step-up {attempt + 1}: the challenge names scope '{' '.join(needed)}'; "
                  f"asking for the union '{' '.join(wanted)}'")
            self.sign_in(wanted)


def text_of(result):
    return " ".join(c.get("text", "") for c in result.get("content", []))


def show(status, body):
    """Print what the call ended with."""
    if "error" in body:
        print(f"Error {body['error']['code']}: {body['error']['message']}")
    elif status == 200 and body["result"].get("isError"):
        print(f"Tool error: {text_of(body['result'])}")
    elif status == 200 and body["result"].get("structuredContent") is not None:
        print("Result: " + json.dumps(body["result"]["structuredContent"], separators=(",", ":")))
    elif status == 200:
        print("Result: " + text_of(body["result"]))


def confirm(client, tool, arguments, state, label=" (confirmation)"):
    answer = {"inputResponses": {"confirm": {"action": "accept", "content": {"confirm": True}}},
              "requestState": state}
    return client.post(tool, arguments, answer, label)


def first_round(client, tool, arguments):
    """Call until the server asks the user to confirm; returns the request state, or None if it did not ask."""
    status, _, body = client.call_with_step_up(tool, arguments)
    result = body.get("result", {})
    if status == 200 and result.get("resultType") == "input_required":
        print("Input required: " + result["inputRequests"]["confirm"]["params"]["message"])
        return result["requestState"]
    show(status, body)
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--user", default="dara", choices=sorted(USERS))
    parser.add_argument("--tool", default="list_accounts")
    parser.add_argument("--args", help="the tool's arguments as JSON")
    parser.add_argument("--scope", help="the scopes to start with (default: the scope in the 401 challenge)")
    parser.add_argument("--replay-as", choices=sorted(USERS), metavar="USER")
    parser.add_argument("--replay-without-scope", action="store_true")
    options = parser.parse_args()
    customer, own, other = USERS[options.user]
    if options.args:
        arguments = json.loads(options.args)
    elif options.tool == "make_payment":
        arguments = {"customer_id": customer, "from_account_id": own, "to_account_id": other, "amount": "1.00",
                     "reference": "Lab s06", "idempotency_key": f"s06-{secrets.token_hex(6)}"}
    else:
        arguments = {"customer_id": customer} if options.tool == "list_accounts" else {}
    if (options.replay_as or options.replay_without_scope) and options.tool != "make_payment":
        sys.exit("The replay options need --tool make_payment")

    server_url = os.environ.get("LEDGERGATE_URL", "http://localhost:8080").rstrip("/")
    # 1. No token yet: the 401 says where the metadata is and which scope to start with.
    client = Client(server_url, None, None, options.user)
    status, params, _ = client.post(options.tool, arguments)
    if status != 401 or "resource_metadata" not in params:
        sys.exit(f"Expected a 401 with a challenge, got HTTP {status}")
    # 2. The metadata, then 3. a token for the scopes we chose: --scope, else the challenge's.
    client.resource, client.server = discover(params["resource_metadata"], server_url + "/mcp")
    start = (options.scope or params.get("scope", "")).split()
    client.sign_in(start)

    if options.replay_as:
        # Dara is asked to confirm a payment. Another user sends her confirmation back.
        state = first_round(client, options.tool, arguments)
        if state is None:
            return
        thief = Client(server_url, client.resource, client.server, options.replay_as)
        thief.sign_in(client.scopes)
        print(f"{options.replay_as} sends {options.user}'s confirmation")
        status, _, body = confirm(thief, options.tool, arguments, state)
        show(status, body)
    elif options.replay_without_scope:
        # The user confirms with a token that no longer has payments:write, then with one that has it.
        state = first_round(client, options.tool, arguments)
        if state is None:
            return
        weak = [s for s in client.scopes if s != "payments:write"]
        client.sign_in(weak)
        print(f"{options.user} sends the confirmation with scope: {' '.join(weak)}")
        status, _, body = confirm(client, options.tool, arguments, state)
        show(status, body)
        client.sign_in(weak + ["payments:write"])
        print(f"{options.user} sends the same confirmation with payments:write")
        status, _, body = confirm(client, options.tool, arguments, state)
        show(status, body)
    else:
        status, _, body = client.call_with_step_up(options.tool, arguments)
        result = body.get("result", {})
        if status == 200 and result.get("resultType") == "input_required":
            print("Input required: " + result["inputRequests"]["confirm"]["params"]["message"] + "  -> accept")
            status, _, body = confirm(client, options.tool, arguments, result["requestState"])
        show(status, body)


if __name__ == "__main__":
    sys.stdout.reconfigure(line_buffering=True)     # printed lines stay in order with errors, also in a pipe
    main()
