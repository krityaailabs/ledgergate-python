"""Section 7: enterprise identity (work/s07/design.md).

Tidewater Joinery Ltd is a business customer of the bank (customer C-2001). Its staff sign in through the company's
own identity provider (the realm `tidewater`, brokered into the bank's realm), and its software calls LedgerGate
with the client credentials grant. These tests play the browser and the clients, as conftest.py does.
Needs --sign-in, Keycloak with both realms from the repo's keycloak/ folder, and the stack's client-site service
(compose.yaml from tag s07). Test 6 needs the private key of the client tidewater-ledger-sync: pass --sync-key
and --client-site-dir (the repo's client-site folder); a missing key file is made and its public half is published.
"""

import base64
import hashlib
import html
import json
import re
import secrets
import time
import uuid
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from conftest import REDIRECT_URI, bearer, call_tool, discover, rpc

FORM = {"elicitation": {"form": {}}}
ASK = "ledgergate accounts:read payments:write"
EXTENSION = "io.modelcontextprotocol/oauth-client-credentials"
NOT_LINKED = "This sign-in is not linked to a bank customer."
UNKNOWN_ACCOUNT = "Unknown account '{}'. Call list_accounts with the customer id to see their accounts."
ASSERTION_TYPE = "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"


# --- helpers ---------------------------------------------------------------------------------------------------

class SignInStopped(Exception):
    """The browser flow ended on a login page, not on the client's redirect."""


def claims(token):
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


def text_of(response):
    result = response.json()["result"]
    assert result["isError"] is True, result
    return " ".join(c["text"] for c in result["content"] if c["type"] == "text").strip()


def page_error(page):
    found = re.search(r'id="input-error"[^>]*>\s*(.*?)\s*</span>', page, re.S) or \
        re.search(r'kc-feedback-text"[^>]*>\s*(.*?)\s*</span>', page, re.S)
    return html.unescape(re.sub(r"<[^>]+>", "", found.group(1))).strip() if found else page[:200]


def browser_flow(url, username, redirect_prefix=REDIRECT_URI, pages=None):
    """Follow redirects like a browser (cookies by hand: Keycloak's are Secure, the test runs on plain http),
    sign in on the first login page, and return the redirect to the client. Raises SignInStopped with the page's
    error text if a login page comes back after the password was sent. `pages` collects the title of each login page."""
    jar, data, posted = {}, None, False
    with httpx.Client(timeout=20) as browser:
        for _ in range(30):
            path = urlsplit(url).path
            cookie = "; ".join(f"{n}={v}" for (n, p), v in jar.items() if path.startswith(p))
            reply = browser.request("POST" if data else "GET", url, data=data, headers={"Cookie": cookie})
            browser.cookies.clear()
            for line in reply.headers.get_list("set-cookie"):
                parts = [x.strip() for x in line.split(";")]
                name, value = parts[0].split("=", 1)
                cookie_path = next((x[5:] for x in parts if x.lower().startswith("path=")), "/")
                if value:
                    jar[(name, cookie_path)] = value
                else:
                    jar.pop((name, cookie_path), None)
            data = None
            if reply.status_code in (302, 303):
                url = urljoin(url, reply.headers["location"])
                if url.startswith(redirect_prefix):
                    return url
                continue
            form = re.search(r'<form[^>]*action="([^"]+)"', reply.text)
            assert reply.status_code == 200 and form and 'name="password"' in reply.text, \
                f"unexpected page {reply.status_code} at {path}"
            if posted:
                raise SignInStopped(page_error(reply.text))
            if pages is not None:
                pages.append(html.unescape(re.search(r"<title>(.*?)</title>", reply.text, re.S).group(1)).strip())
            posted = True
            url, data = html.unescape(form.group(1)), {"username": username, "password": f"{username}-local-only"}
    raise AssertionError("too many redirects")


def pkce():
    verifier = secrets.token_urlsafe(48)
    return verifier, base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


def corporate_sign_in(resource, server, user, scope=ASK, hint="tidewater", pages=None):
    """The authorization code flow at the bank, as ledgergate-lab, with kc_idp_hint; returns the access token."""
    verifier, challenge = pkce()
    query = {"response_type": "code", "client_id": "ledgergate-lab", "redirect_uri": REDIRECT_URI, "scope": scope,
             "state": secrets.token_urlsafe(16), "code_challenge": challenge, "code_challenge_method": "S256",
             "resource": resource["resource"]} | ({"kc_idp_hint": hint} if hint else {})
    final = browser_flow(server["authorization_endpoint"] + "?" + urlencode(query), user, pages=pages)
    callback = dict(parse_qsl(urlsplit(final).query))
    assert callback.get("state") == query["state"] and callback.get("iss") == server["issuer"], callback
    token = httpx.post(server["token_endpoint"], timeout=20, data={
        "grant_type": "authorization_code", "code": callback["code"], "redirect_uri": REDIRECT_URI,
        "client_id": "ledgergate-lab", "code_verifier": verifier, "resource": resource["resource"]})
    assert token.status_code == 200, token.text
    return token.json()["access_token"]


def payment(**changes):
    return {"customer_id": "C-2001", "from_account_id": "A-2101", "to_account_id": "A-2102", "amount": "25.00",
            "reference": "Contract test s07", "idempotency_key": f"ct-s07-{uuid.uuid4().hex[:12]}"} | changes


def b64url(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def int_bytes(number):
    return number.to_bytes((number.bit_length() + 7) // 8, "big")


def jwks_of(key):
    """The public key as a JWKS, named by its RFC 7638 thumbprint (Keycloak caches a client's keys by kid)."""
    numbers = key.public_key().public_numbers()
    n, e = b64url(int_bytes(numbers.n)), b64url(int_bytes(numbers.e))
    members = json.dumps({"e": e, "kty": "RSA", "n": n}, separators=(",", ":"), sort_keys=True)
    kid = b64url(hashlib.sha256(members.encode()).digest())
    return kid, {"keys": [{"kty": "RSA", "kid": kid, "use": "sig", "alg": "RS256", "n": n, "e": e}]}


def sign_assertion(key, kid, client_id, audience):
    """A private_key_jwt client assertion (RFC 7523): audience is the issuer (RFC 10070). RS256, valid 60 s."""
    now = int(time.time())
    head = b64url(json.dumps({"alg": "RS256", "typ": "JWT", "kid": kid}, separators=(",", ":")).encode())
    body = b64url(json.dumps({"iss": client_id, "sub": client_id, "aud": audience, "jti": str(uuid.uuid4()),
                              "iat": now, "exp": now + 60}, separators=(",", ":")).encode())
    signature = key.sign(f"{head}.{body}".encode(), padding.PKCS1v15(), hashes.SHA256())
    return f"{head}.{body}.{b64url(signature)}"


# --- fixtures --------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def base(http):
    return str(http.base_url).rstrip("/")


@pytest.fixture(scope="module")
def metadata(base):
    return discover(base + "/.well-known/oauth-protected-resource/mcp", base + "/mcp")


@pytest.fixture(scope="module")
def femi(base, metadata):
    with bearer(base, corporate_sign_in(*metadata, "femi")) as client:
        yield client


@pytest.fixture(scope="module")
def gil(base, metadata):
    with bearer(base, corporate_sign_in(*metadata, "gil")) as client:
        yield client


@pytest.fixture(scope="module")
def sync_key(request):
    """The private key of tidewater-ledger-sync, and its kid. Made and published here if the file is missing."""
    path, site = request.config.getoption("--sync-key"), request.config.getoption("--client-site-dir")
    if path and Path(path).exists():
        key = serialization.load_pem_private_key(Path(path).read_bytes(), password=None)
    elif site:
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        if path:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                     serialization.NoEncryption()))
    else:
        pytest.skip("pass --sync-key (the key the helper made) or --client-site-dir (where a new key is published)")
    kid, jwks = jwks_of(key)
    if site:                                    # publish the matching public key for Keycloak to fetch
        target = Path(site) / "jwks" / "tidewater-ledger-sync.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(jwks, indent=2) + "\n", encoding="utf-8")
    return key, kid


def service_token(server, resource, **form):
    return httpx.post(server["token_endpoint"], timeout=20, data={
        "grant_type": "client_credentials", "resource": resource["resource"], "scope": "ledgergate accounts:read"
    } | form)


@pytest.fixture(scope="module")
def sync_token(metadata, sync_key):
    resource, server = metadata
    key, kid = sync_key
    reply = service_token(server, resource, client_assertion_type=ASSERTION_TYPE,
                          client_assertion=sign_assertion(key, kid, "tidewater-ledger-sync", server["issuer"]))
    assert reply.status_code == 200, reply.text
    return reply.json()["access_token"]


# --- 1 and 2: Femi signs in through Tidewater -------------------------------------------------------------------

def test_1_the_hint_sends_the_browser_to_tidewaters_login_and_back_with_a_bank_token(metadata, base):
    resource, server = metadata
    pages = []
    token = claims(corporate_sign_in(resource, server, "femi", pages=pages))
    assert pages == ["Sign in to Tidewater Joinery (lab stand-in for the company's identity provider)"], pages
    assert token["customer_id"] == "C-2001" and token["iss"] == server["issuer"]
    assert resource["resource"] in ([token["aud"]] if isinstance(token["aud"], str) else token["aud"])
    assert "payments:write" in token["scope"].split()


def test_1_the_token_opens_the_server(femi):
    assert rpc(femi, "tools/list").status_code == 200


def test_2_femi_sees_the_companys_two_accounts_and_nobody_elses(femi):
    accounts = call_tool(femi, "list_accounts", {"customer_id": "C-2001"}).json()["result"]["structuredContent"]
    assert sorted(a["account_id"] for a in accounts["accounts"]) == ["A-2101", "A-2102"]
    other = call_tool(femi, "get_account", {"account_id": "A-2001"})          # Ada's account
    assert text_of(other).endswith(UNKNOWN_ACCOUNT.format("A-2001"))


# --- 3: the company cannot choose the customer ------------------------------------------------------------------

def test_3_the_customer_comes_from_the_door_not_from_a_claim_the_company_sends(request, metadata, femi):
    resource, server = metadata
    realm = server["issuer"].replace("/realms/ledgergate", "/realms/tidewater")
    verifier, challenge = pkce()
    broker_endpoint = server["issuer"] + "/broker/tidewater/endpoint"
    query = {"response_type": "code", "client_id": "ledgergate-broker", "redirect_uri": broker_endpoint,
             "scope": "openid", "state": "s", "code_challenge": challenge, "code_challenge_method": "S256"}
    final = browser_flow(realm + "/protocol/openid-connect/auth?" + urlencode(query), "femi",
                         redirect_prefix=broker_endpoint)
    code = dict(parse_qsl(urlsplit(final).query))["code"]
    tidewater = httpx.post(realm + "/protocol/openid-connect/token", timeout=20, data={
        "grant_type": "authorization_code", "code": code, "redirect_uri": broker_endpoint,
        "client_id": "ledgergate-broker", "client_secret": request.config.getoption("--broker-secret"),
        "code_verifier": verifier})
    assert tidewater.status_code == 200, tidewater.text
    assert claims(tidewater.json()["access_token"])["customer_id"] == "C-1004"     # what the company says
    assert claims(femi.headers["Authorization"].split()[1])["customer_id"] == "C-2001"   # what the bank decides


# --- 4: groups become permissions -------------------------------------------------------------------------------

def test_4_a_bookkeeper_gets_no_payments_scope_and_an_approver_gets_the_question(gil, femi):
    token = claims(gil.headers["Authorization"].split()[1])
    assert "payments:write" not in token["scope"].split() and "accounts:read" in token["scope"].split()
    reply = call_tool(gil, "make_payment", payment())
    assert reply.status_code == 403
    assert reply.headers["www-authenticate"].count('error="insufficient_scope"') == 1
    assert 'scope="ledgergate payments:write"' in reply.headers["www-authenticate"]
    asked = call_tool(femi, "make_payment", payment(), capabilities=FORM)       # no confirmation: no money moves
    assert asked.status_code == 200 and asked.json()["result"]["resultType"] == "input_required"


# --- 5: the company switches Femi off ---------------------------------------------------------------------------

def test_5_a_disabled_company_user_cannot_sign_in_again_but_an_issued_token_lives_until_it_expires(
        request, base, metadata):
    resource, server = metadata
    old = corporate_sign_in(resource, server, "femi")
    keycloak = urlsplit(server["issuer"])
    keycloak = f"{keycloak.scheme}://{keycloak.netloc}"
    admin = httpx.post(keycloak + "/realms/master/protocol/openid-connect/token", timeout=20, data={
        "grant_type": "password", "client_id": "admin-cli", "username": request.config.getoption("--kc-admin-user"),
        "password": request.config.getoption("--kc-admin-password")})
    assert admin.status_code == 200, admin.text
    auth = {"Authorization": "Bearer " + admin.json()["access_token"]}
    users = httpx.get(keycloak + "/admin/realms/tidewater/users", params={"username": "femi", "exact": "true"},
                      headers=auth, timeout=20).json()
    url = f"{keycloak}/admin/realms/tidewater/users/{users[0]['id']}"
    try:
        assert httpx.put(url, json={"enabled": False}, headers=auth, timeout=20).status_code == 204
        with pytest.raises(SignInStopped) as stopped:
            corporate_sign_in(resource, server, "femi")
        assert "Account is disabled" in str(stopped.value)
        with bearer(base, old) as client:            # the token was issued before; it works until it expires
            reply = call_tool(client, "list_accounts", {"customer_id": "C-2001"})
            assert reply.status_code == 200 and not reply.json()["result"].get("isError")
    finally:
        assert httpx.put(url, json={"enabled": True}, headers=auth, timeout=20).status_code == 204


# --- 6: a machine with a private key ----------------------------------------------------------------------------

def test_6_the_sync_client_gets_the_customers_token_without_the_payments_scope(base, sync_token):
    token = claims(sync_token)
    assert token["azp"] == "tidewater-ledger-sync" and token["customer_id"] == "C-2001"
    assert "payments:write" not in token["scope"].split()
    with bearer(base, sync_token) as client:
        own = call_tool(client, "list_transactions", {"account_id": "A-2101"})
        assert own.status_code == 200 and own.json()["result"]["structuredContent"]["transactions"]
        other = call_tool(client, "list_transactions", {"account_id": "A-2001"})
        assert text_of(other).endswith(UNKNOWN_ACCOUNT.format("A-2001"))
        assert call_tool(client, "make_payment", payment()).status_code == 403


# --- 7: the server says it accepts them -------------------------------------------------------------------------

def test_7_server_discover_lists_the_client_credentials_extension(base, sync_token):
    with bearer(base, sync_token) as client:
        reply = rpc(client, "server/discover")
    assert reply.status_code == 200, reply.text
    assert EXTENSION in reply.json()["result"]["capabilities"]["extensions"]


# --- 8: a machine with no customer ------------------------------------------------------------------------------

def test_8_a_service_client_with_no_customer_is_not_linked_to_a_bank_customer(request, base, metadata):
    resource, server = metadata
    reply = service_token(server, resource, client_id="bank-reconciler",
                          client_secret=request.config.getoption("--reconciler-secret"))
    assert reply.status_code == 200, reply.text
    token = reply.json()["access_token"]
    assert claims(token).get("customer_id") is None
    with bearer(base, token) as client:
        assert text_of(call_tool(client, "list_accounts", {"customer_id": "C-2001"})).endswith(NOT_LINKED)


# --- 9: a machine cannot ask for the payments scope -------------------------------------------------------------

def test_9_a_service_client_asking_for_the_payments_scope_gets_invalid_scope(metadata, sync_key):
    resource, server = metadata
    key, kid = sync_key
    reply = service_token(server, resource, scope=ASK, client_assertion_type=ASSERTION_TYPE,
                          client_assertion=sign_assertion(key, kid, "tidewater-ledger-sync", server["issuer"]))
    assert reply.status_code == 400 and reply.json()["error"] == "invalid_scope", reply.text


# --- 10: the authorization server says what it accepts ----------------------------------------------------------

def test_10_the_authorization_server_lists_private_key_jwt(metadata):
    assert "private_key_jwt" in metadata[1]["token_endpoint_auth_methods_supported"]
