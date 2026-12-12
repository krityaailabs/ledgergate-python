"""Lab s05 helper: reach LedgerGate through a client registered one of three ways.

    uv run python labs/s05/connect.py pre-registered     the bank's own client, set up in Keycloak by an admin
    uv run python labs/s05/connect.py cimd               Budget Helper, known by the URL of its metadata document
    uv run python labs/s05/connect.py dcr                Budget Helper registers itself first (deprecated route)
    uv run python labs/s05/connect.py auto               the first route that applies, in the spec's order
    uv run python labs/s05/connect.py pre-registered --mix-up
                                                         the browser is sent to another issuer's address

It does what an MCP client does and plays the browser too:
  1. read LedgerGate's metadata (RFC 9728) and its authorization server's metadata (RFC 8414), and see which
     registration routes that server offers;
  2. get a client ID by the route you chose;
  3. run the authorization code flow with PKCE (S256) and "resource" (RFC 8707), recording the issuer;
  4. sign in as Dara with her test password and, if Keycloak asks, answer its consent screen with Yes;
  5. check the authorization response: first its issuer (RFC 9207), then its state;
  6. swap the code for a token, and call tools/list on LedgerGate with it.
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
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

USER = "dara"
REDIRECT_URI = "http://127.0.0.1:8976/callback"     # in every client's registration; nothing listens there
# Pre-registered client IDs, one per authorization server, keyed by its issuer (the spec's Authorization Server
# Binding): never reuse a client ID with another authorization server.
PRE_REGISTERED = {"http://localhost:8180/realms/ledgergate": "ledgergate-lab"}
# Budget Helper's metadata document. Its URL is its client ID (Client ID Metadata Documents).
CIMD_CLIENT_ID = "http://client-site/budget-helper.json"
ROUTES = ("pre-registered", "cimd", "dcr", "auto")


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


def get_json(url):
    status, _, body = call(url)
    try:
        return status, (json.loads(body) if status == 200 else None)
    except ValueError:
        return status, None


def issuer_problem(iss, recorded_issuer, advertised):
    """RFC 9207 section 2.4, as the MCP spec's table puts it. Returns why the authorization response must be
    refused, or None. Call it before anything else is done with the response, including showing its error.

      iss          the "iss" parameter of the response (None when absent)
      recorded_issuer  the issuer recorded when the request was sent, from validated metadata
      advertised   authorization_response_iss_parameter_supported from that metadata
    """
    if iss is None:
        if advertised:
            return "the authorization server sends iss, but this response has none"
        return None
    if iss != recorded_issuer:      # simple string comparison: no case folding, no slash or port tidying
        return f"the authorization response names issuer {iss}, but the request went to {recorded_issuer}"
    return None


def response_problem(callback, flow, advertised):
    """What is wrong with an authorization response, in the order it is checked: its issuer first, then its state,
    and only then an error it reports. None when its code may be used."""
    problem = issuer_problem(callback.get("iss"), flow["issuer"], advertised)
    if problem:
        return f"Refused: {problem}. The code was not sent anywhere."
    if callback.get("state") != flow["state"]:
        return "Refused: the state does not match this request"
    if "error" in callback:
        return f"The authorization server said {callback['error']}: {callback.get('error_description', '')}"
    return None


def choose_route(issuer, auth_server):
    """The spec's order: a pre-registered client ID for this issuer, then CIMD if the server says it supports
    it, then Dynamic Client Registration if it has an endpoint. None: ask the user for a client ID."""
    if issuer in PRE_REGISTERED:
        return "pre-registered"
    if auth_server.get("client_id_metadata_document_supported") is True:
        return "cimd"
    if auth_server.get("registration_endpoint"):
        return "dcr"
    return None


def discover(server_url):
    """LedgerGate's metadata, then its authorization server's, each checked as the spec asks."""
    status, resource = get_json(server_url + "/.well-known/oauth-protected-resource/mcp")
    if resource is None:
        sys.exit(f"No metadata at {server_url} (HTTP {status}); is LEDGERGATE_URL right?")
    if resource.get("resource") != server_url + "/mcp":          # RFC 9728 3.3: is it about this server?
        sys.exit(f"The metadata is for another resource: {resource.get('resource')}")
    if not resource.get("authorization_servers"):
        sys.exit("The metadata names no authorization server")
    issuer = resource["authorization_servers"][0]
    parts = urlsplit(issuer)
    origin, path = f"{parts.scheme}://{parts.netloc}", parts.path.rstrip("/")
    for url in (f"{origin}/.well-known/oauth-authorization-server{path}",
                f"{origin}/.well-known/openid-configuration{path}",
                f"{origin}{path}/.well-known/openid-configuration"):
        status, auth_server = get_json(url)
        if auth_server is not None:
            break
    if auth_server is None or auth_server.get("issuer") != issuer:   # RFC 8414 3.3
        sys.exit(f"No metadata for {issuer}, or it names another issuer")
    if "S256" not in auth_server.get("code_challenge_methods_supported", []):
        sys.exit(f"{issuer} does not support PKCE with S256")
    return resource, issuer, auth_server


def register(auth_server, scope):
    """Dynamic Client Registration (RFC 7591): ask the authorization server for a new client ID."""
    endpoint = auth_server.get("registration_endpoint")
    if not endpoint:
        sys.exit("This authorization server has no registration_endpoint")
    request = {"client_name": "Budget Helper", "redirect_uris": [REDIRECT_URI],
               "grant_types": ["authorization_code"], "response_types": ["code"],
               "token_endpoint_auth_method": "none",      # a public client: no secret
               "application_type": "native",              # a tool on this machine with a loopback redirect
               "scope": scope}
    status, _, body = call(endpoint, body=json.dumps(request).encode(),
                           headers={"Content-Type": "application/json"})
    if status != 201:
        sys.exit(f"Registration refused (HTTP {status}): {body}")
    client_id = json.loads(body)["client_id"]
    print(f"Registered at {endpoint}: HTTP {status}, client_id {client_id}")
    return client_id


def page_lines(page):
    """The visible lines of the consent screen's title and list, as a user would read them."""
    parts = re.findall(r'id="kc-page-title">(.*?)</h1>|<li(?:\s[^>]*)?>(.*?)</li>', page, re.DOTALL)
    texts = [re.sub(r"<[^>]+>", " ", a or b) for a, b in parts]
    return [" ".join(html.unescape(t).split()) for t in texts if t.strip()]


def sign_in(auth_url, cookies):
    """The login form, then the consent screen if Keycloak shows one. Returns the redirect to the client."""
    status, headers, page = call(auth_url)
    form = re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', page)
    if form is None:                 # Keycloak shows an error page or redirects with an error instead
        location = headers.get("Location")
        if location:
            return location
        message = re.search(r'class="instruction">([^<]*)', page)
        sys.exit(f"No login page (HTTP {status}): "
                 f"{html.unescape(message.group(1)).strip() if message else 'is Keycloak running?'}")
    # Keycloak's cookies are marked Secure; on plain http we send them back by hand.
    cookies.extend(c.split(";", 1)[0] for c in headers.get_all("Set-Cookie") or [])
    status, headers, _ = call(html.unescape(form.group(1)),
                              {"username": USER, "password": f"{USER}-local-only"}, {"Cookie": "; ".join(cookies)})
    if status != 302:
        sys.exit(f"Sign-in failed for {USER} (HTTP {status})")
    location = urljoin(auth_url, headers["Location"])
    if "/login-actions/required-action" in location:            # Keycloak asks the user to consent
        status, _, page = call(location, headers={"Cookie": "; ".join(cookies)})
        print("Consent screen: " + " | ".join(page_lines(page)) + "  -> Yes")
        form = re.search(r'<form[^>]*action="([^"]+)"[^>]*method="POST"', page)
        code = re.search(r'name="code" value="([^"]*)"', page)
        if form is None or code is None:
            sys.exit(f"Unexpected consent page (HTTP {status})")
        status, headers, _ = call(urljoin(auth_url, html.unescape(form.group(1))),
                                  {"code": code.group(1), "accept": "Yes"}, {"Cookie": "; ".join(cookies)})
        if status != 302:
            sys.exit(f"Consent failed (HTTP {status})")
        location = headers["Location"]
    return location


def claims(token):
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


def tools_list(server_url, token):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"_meta": {
        "io.modelcontextprotocol/protocolVersion": "2026-07-28",
        "io.modelcontextprotocol/clientInfo": {"name": "lab-s05-connect", "version": "1.0.0"},
        "io.modelcontextprotocol/clientCapabilities": {}}}}
    status, _, text = call(server_url + "/mcp", body=json.dumps(body).encode(), headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2026-07-28",
        "Mcp-Method": "tools/list"})
    count = len(json.loads(text)["result"]["tools"]) if status == 200 else None
    print(f"LedgerGate tools/list: HTTP {status}" + (f", {count} tools" if count is not None else ""))
    if status != 200:
        sys.exit(1)


def main(route, mix_up=False):
    server_url = os.environ.get("LEDGERGATE_URL", "http://localhost:8080").rstrip("/")
    # 1. Who issues LedgerGate's tokens, and how can a client get a client ID there?
    resource, issuer, auth_server = discover(server_url)
    print(f"Authorization server: {issuer}")
    print(f"  pre-registered client ID for this issuer: {PRE_REGISTERED.get(issuer, 'none')}")
    print(f"  client_id_metadata_document_supported: "
          f"{json.dumps(auth_server.get('client_id_metadata_document_supported', False))}")
    print(f"  registration_endpoint: {auth_server.get('registration_endpoint', 'none')}")
    scope = " ".join(resource.get("scopes_supported", []))
    # 2. A client ID, by the route asked for.
    if route == "auto":
        route = choose_route(issuer, auth_server)
        if route is None:
            sys.exit("No route applies: enter a client ID by hand")
    print(f"Route: {route}")
    if route == "pre-registered":
        if issuer not in PRE_REGISTERED:
            sys.exit(f"No pre-registered client ID for {issuer}; never reuse one from another server")
        client_id = PRE_REGISTERED[issuer]
    elif route == "cimd":
        if auth_server.get("client_id_metadata_document_supported") is not True:
            sys.exit(f"{issuer} does not say it supports Client ID Metadata Documents")
        client_id = CIMD_CLIENT_ID
    else:
        client_id = register(auth_server, "ledgergate")    # the client's own scope; the sign-in asks for the rest
    print(f"client_id: {client_id}")
    # 3. The authorization request. The issuer is recorded with the PKCE verifier and the state.
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    flow = {"issuer": issuer, "verifier": verifier, "state": secrets.token_urlsafe(16)}
    query = {"response_type": "code", "client_id": client_id, "redirect_uri": REDIRECT_URI, "scope": scope,
             "state": flow["state"], "code_challenge": challenge, "code_challenge_method": "S256",
             "resource": resource["resource"]}
    endpoint = auth_server["authorization_endpoint"]
    if mix_up:   # as an attacker's authorization server would: send the user on to another issuer
        endpoint = endpoint.replace("//localhost:", "//127.0.0.1:", 1)
        print(f"--mix-up: the browser is sent to {endpoint}")
    # 4. The user signs in (and consents, for a client the bank has not set up itself).
    location = sign_in(endpoint + "?" + urlencode(query), [])
    callback = {k: v[0] for k, v in parse_qs(urlsplit(location).query).items()}
    # 5. Check the response before using anything in it: its issuer first, then its state.
    problem = response_problem(callback, flow,
                               auth_server.get("authorization_response_iss_parameter_supported") is True)
    if problem:
        sys.exit(problem)
    print(f"Authorization response: iss = {callback.get('iss', '(none)')}")     # printed once it is checked
    # 6. The code buys a token at the recorded issuer's token endpoint, for LedgerGate.
    status, _, body = call(auth_server["token_endpoint"], {
        "grant_type": "authorization_code", "code": callback["code"], "redirect_uri": REDIRECT_URI,
        "client_id": client_id, "code_verifier": flow["verifier"], "resource": resource["resource"]})
    if status != 200:
        sys.exit(f"Token request failed (HTTP {status}): {body}")
    token = json.loads(body)["access_token"]
    payload = claims(token)
    print(f"Token: iss = {payload.get('iss')}, azp = {payload.get('azp')}, aud = {payload.get('aud')}")
    tools_list(server_url, token)


if __name__ == "__main__":
    sys.stdout.reconfigure(line_buffering=True)     # printed lines stay in order with errors, also in a pipe
    args = [a for a in sys.argv[1:] if a != "--mix-up"]
    if len(args) != 1 or args[0] not in ROUTES:
        sys.exit("usage: connect.py pre-registered|cimd|dcr|auto [--mix-up]")
    main(args[0], "--mix-up" in sys.argv[1:])
