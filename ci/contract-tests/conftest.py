"""Shared helpers for the LedgerGate contract tests (HTTP only, no SDK)."""

import itertools

import httpx
import pytest

PROTOCOL_VERSION = "2026-07-28"
META_VERSION = "io.modelcontextprotocol/protocolVersion"
META_CLIENT_CAPS = "io.modelcontextprotocol/clientCapabilities"
META_CLIENT_INFO = "io.modelcontextprotocol/clientInfo"
META_SERVER_INFO = "io.modelcontextprotocol/serverInfo"

_ids = itertools.count(1)


def pytest_addoption(parser):
    parser.addoption("--base-url", default="http://localhost:8080",
                     help="Base URL of the LedgerGate server under test")
    # Section 4: a server from s04 on asks for an access token. See the end of this file.
    parser.addoption("--sign-in", action="store_true",
                     help="When the server answers 401, sign in through its authorization server and retry")
    parser.addoption("--user", default="dara", help="Test user to sign in as (Keycloak realm 'ledgergate')")
    parser.addoption("--password", default="dara-local-only", help="That user's test password")
    # Section 6: the Cards API, a downstream service published on this machine for the tests of s06.
    parser.addoption("--cards-url", default="http://127.0.0.1:8190", help="Base URL of the Cards API (s06)")
    # Section 7: enterprise identity (the tidewater realm, two service clients). All values are lab test values.
    parser.addoption("--sync-key", default="", help="PEM private key of the client tidewater-ledger-sync (s07); "
                     "if the file is missing it is made, and the public key is written into --client-site-dir")
    parser.addoption("--client-site-dir", default="", help="The repo's client-site folder, where the public key "
                     "(jwks/tidewater-ledger-sync.json) is published for Keycloak (s07)")
    parser.addoption("--kc-admin-user", default="admin", help="Keycloak master admin (s07: plays Tidewater's IT)")
    parser.addoption("--kc-admin-password", default="admin-local-only", help="That admin's test password (s07)")
    parser.addoption("--reconciler-secret", default="local-only-reconciler-secret-0123456789",
                     help="Client secret of bank-reconciler (s07)")
    parser.addoption("--broker-secret", default="local-only-tidewater-broker-0123456789",
                     help="Client secret of the bank in the tidewater realm (s07)")
    # Section 12: the trace and metric backends of the observability stack (compose.observability.yaml).
    parser.addoption("--jaeger-url", default="http://127.0.0.1:16686", help="Jaeger's query address (s12)")
    parser.addoption("--prometheus-url", default="http://127.0.0.1:9090", help="Prometheus's address (s12)")
    parser.addoption("--repo-dir", default="", help="The LedgerGate repo whose stack is running (s14: its composed "
                     "configuration and its containers' logs)")


@pytest.fixture(scope="session")
def http(request):
    with httpx.Client(base_url=request.config.getoption("--base-url"), timeout=15,
                      **_sign_in_options(request.config)) as client:
        yield client


def meta(capabilities=None, version=PROTOCOL_VERSION):
    return {
        META_VERSION: version,
        META_CLIENT_INFO: {"name": "ledgergate-contract-tests", "version": "1.0.0"},
        META_CLIENT_CAPS: capabilities if capabilities is not None else {},
    }


def rpc(http, method, params=None, *, name=None, capabilities=None, headers=None,
        drop_headers=(), with_meta=True, version=PROTOCOL_VERSION):
    """Send one MCP request the way the 2026-07-28 Streamable HTTP transport requires."""
    body_params = dict(params or {})
    if with_meta:
        body_params["_meta"] = meta(capabilities, version)
    send = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": version,
        "Mcp-Method": method,
    }
    if name is not None:
        send["Mcp-Name"] = name
    send.update(headers or {})
    for header in drop_headers:
        send.pop(header, None)
    body = {"jsonrpc": "2.0", "id": next(_ids), "method": method, "params": body_params}
    return http.post("/mcp", json=body, headers=send)


def call_tool(http, tool, arguments, *, capabilities=None, extra=None):
    params = {"name": tool, "arguments": arguments, **(extra or {})}
    return rpc(http, "tools/call", params, name=tool, capabilities=capabilities)


# --- Section 4: signing in ---------------------------------------------------------------------------
# With --sign-in, the shared client does what an MCP client must on a 401 (MCP 2026-07-28, authorization):
# read resource_metadata from the challenge, fetch the server's metadata (RFC 9728), discover its
# authorization server (RFC 8414 / OpenID Connect, in the spec's order), and run the authorization code flow
# with PKCE (S256) and the resource parameter (RFC 8707). It plays the browser too: it fills in Keycloak's
# login form with the test user's password. The token is reused for the whole run. Without --sign-in a
# server before s04 works as before, and a 401 stops the test with a hint.

import base64  # noqa: E402
import hashlib  # noqa: E402
import html  # noqa: E402
import re  # noqa: E402
import secrets  # noqa: E402
from urllib.parse import parse_qs, urlencode, urlsplit  # noqa: E402

REDIRECT_URI = "http://127.0.0.1:8976/callback"    # registered for ledgergate-lab; nothing listens there


def challenge(response):
    """The parameters of a Bearer WWW-Authenticate header, as a dict (empty if there is none)."""
    header = response.headers.get("www-authenticate", "")
    if not header.lower().startswith("bearer"):
        return {}
    return {k.lower(): v for k, v in re.findall(r'([A-Za-z_]+)="([^"]*)"', header)}


def discover(resource_metadata_url, called_url):
    """The server's metadata and its authorization server's metadata, each checked as the spec asks."""
    resource = httpx.get(resource_metadata_url, timeout=15).json()
    assert resource["resource"] == called_url, "RFC 9728 3.3: metadata is for another resource"
    issuer = resource["authorization_servers"][0]
    parts = urlsplit(issuer)
    origin, path = f"{parts.scheme}://{parts.netloc}", parts.path.rstrip("/")
    for url in (f"{origin}/.well-known/oauth-authorization-server{path}",
                f"{origin}/.well-known/openid-configuration{path}",
                f"{origin}{path}/.well-known/openid-configuration"):
        reply = httpx.get(url, timeout=15)
        if reply.status_code == 200:
            server = reply.json()
            assert server["issuer"] == issuer, f"{url} names another issuer"
            assert "S256" in server.get("code_challenge_methods_supported", []), "no PKCE"
            return resource, server
    raise AssertionError(f"no authorization server metadata for {issuer}")


def sign_in(resource, server, user, password, scope=None, client_id="ledgergate-lab", authority=None):
    """Code flow with PKCE for one user; returns the access token. `authority` replaces host:port in the
    authorization server's addresses (Section 4 uses it to get a token from another issuer)."""
    def at(url):
        return url if authority is None else url.replace(urlsplit(url).netloc, authority, 1)

    verifier = secrets.token_urlsafe(48)
    code_challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    query = {"response_type": "code", "client_id": client_id, "redirect_uri": REDIRECT_URI,
             "state": secrets.token_urlsafe(16), "code_challenge": code_challenge,
             "code_challenge_method": "S256", "resource": resource["resource"]}
    scope = scope or " ".join(resource.get("scopes_supported", []))
    if scope:                         # the spec: no scope parameter when the server lists none
        query["scope"] = scope
    with httpx.Client(timeout=15) as browser:
        page = browser.get(at(server["authorization_endpoint"]) + "?" + urlencode(query))
        form = re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', page.text)
        assert form, f"no login form: {page.status_code}"
        # Keycloak's cookies are marked Secure; over plain http on localhost they are sent back by hand.
        cookies = "; ".join(c.split(";", 1)[0] for c in page.headers.get_list("set-cookie"))
        browser.cookies.clear()
        answer = browser.post(html.unescape(form.group(1)), headers={"Cookie": cookies},
                              data={"username": user, "password": password, "credentialId": ""})
        assert answer.status_code == 302, f"sign-in failed for {user}: {answer.status_code}"
        callback = parse_qs(urlsplit(answer.headers["location"]).query)
        assert callback["state"] == [query["state"]], "state does not match"
        expected_iss = server["issuer"] if authority is None else at(server["issuer"])
        assert callback.get("iss") == [expected_iss], "RFC 9207: the response names another issuer"
        token = browser.post(at(server["token_endpoint"]), data={
            "grant_type": "authorization_code", "code": callback["code"][0], "redirect_uri": REDIRECT_URI,
            "client_id": client_id, "code_verifier": verifier, "resource": resource["resource"]})
        assert token.status_code == 200, token.text
        return token.json()["access_token"]


class SignIn(httpx.Auth):
    """httpx hook: on a 401 Bearer challenge, sign in and send the request again with the token.

    Section 6 (MCP 2026-07-28, authorization, scope selection and step-up): the scope to ask for is the
    challenge's `scope` first, else everything the server's metadata lists. On a 403 with
    error="insufficient_scope" it signs in again for the union of the scopes it asked for before and the
    ones the challenge names, and retries. At most one sign-in and one step-up per request.
    """

    def __init__(self, user, password):
        self.user, self.password, self.token, self.scopes = user, password, None, []

    def auth_flow(self, request):
        if self.token is not None:
            request.headers["Authorization"] = f"Bearer {self.token}"
        response = yield request
        for _ in range(2):
            params = challenge(response)
            stepping_up = response.status_code == 403 and params.get("error") == "insufficient_scope"
            if "resource_metadata" not in params or not (response.status_code == 401 or stepping_up):
                return
            called = str(request.url.copy_with(query=None))
            resource, server = discover(params["resource_metadata"], called)
            asked = params["scope"].split() if "scope" in params else resource.get("scopes_supported", [])
            self.scopes = list(dict.fromkeys(self.scopes + asked))
            self.token = sign_in(resource, server, self.user, self.password, scope=" ".join(self.scopes))
            request.headers["Authorization"] = f"Bearer {self.token}"
            response = yield request


def fetch_token(base_url, user, scope=None):
    """A token for one test user with exactly the scopes asked for (no step-up): for tests of a 403."""
    base = base_url.rstrip("/")
    resource, server = discover(base + "/.well-known/oauth-protected-resource/mcp", base + "/mcp")
    return sign_in(resource, server, user, f"{user}-local-only", scope=scope)


def bearer(base_url, token):
    """A plain client that sends the given token and never signs in again by itself."""
    return httpx.Client(base_url=base_url, timeout=15, headers={"Authorization": f"Bearer {token}"})


def _hint(response):
    if response.status_code == 401:
        raise pytest.UsageError("LedgerGate asked for an access token (401): run pytest with --sign-in")


def _sign_in_options(config, user=None):
    if config.getoption("--sign-in"):
        user = user or config.getoption("--user")
        # `--password` is the --user's password; the other test users' passwords follow the realm's pattern.
        password = (config.getoption("--password") if user == config.getoption("--user")
                    else f"{user}-local-only")
        return {"auth": SignIn(user, password)}
    return {"event_hooks": {"response": [_hint]}}


# --- Section 6: a client for another test user ---------------------------------------------------------
# A tool answers only for the signed-in customer, so a test about Ada's data signs in as Ada. Without --sign-in
# (a server before Section 4) every name gives the same plain client as `http`: there is one unnamed user then.

def _client_for(request, user):
    with httpx.Client(base_url=request.config.getoption("--base-url"), timeout=15,
                      **_sign_in_options(request.config, user)) as client:
        yield client


@pytest.fixture(scope="session")
def ada(request):      # customer C-1001: A-2001, A-2002
    yield from _client_for(request, "ada")


@pytest.fixture(scope="session")
def bram(request):     # customer C-1002: A-2003
    yield from _client_for(request, "bram")


@pytest.fixture(scope="session")
def chen(request):     # customer C-1003: A-2004, A-2005 (frozen)
    yield from _client_for(request, "chen")
