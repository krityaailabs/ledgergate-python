"""Section 5: three registration routes reach one LedgerGate (work/s05/design.md).

One user (Dara), one server, one authorization server, three clients: `ledgergate-lab` (pre-registered in the
realm), Budget Helper by its Client ID Metadata Document (served by the stack's `client-site` service), and
Budget Helper registered through Dynamic Client Registration (deprecated in 2026-07-28, kept for older
authorization servers). These tests play the client and the browser, as conftest.py does, and also answer
Keycloak's consent screen, which it shows for a client the bank did not set up itself.
Keycloak must be running with the realm from the repo's keycloak/ folder and the stack's client-site service.
"""

import base64
import hashlib
import html
import json
import re
import secrets
import time
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

import httpx
import pytest

from conftest import call_tool, discover, rpc

METADATA_PATH = "/.well-known/oauth-protected-resource/mcp"
REDIRECT_URI = "http://127.0.0.1:8976/callback"         # in every lab client's registration; nothing listens
CIMD_CLIENT_ID = "http://client-site/budget-helper.json"
COPIED_CIMD_CLIENT_ID = "http://client-site/copied-budget-helper.json"   # its document names CIMD_CLIENT_ID
FORM = {"elicitation": {"form": {}}}


@pytest.fixture(scope="module")
def base(http):
    return str(http.base_url).rstrip("/")


@pytest.fixture(scope="module")
def found(base):
    """LedgerGate's metadata and its authorization server's, found the way a client finds them."""
    return discover(base + METADATA_PATH, base + "/mcp")


def claims(token):
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


def register(server, redirect_uris=(REDIRECT_URI,), scope="ledgergate"):
    """Dynamic Client Registration (RFC 7591) of a public client on this machine."""
    return httpx.post(server["registration_endpoint"], timeout=15, json={
        "client_name": "Budget Helper (contract tests)", "redirect_uris": list(redirect_uris),
        "grant_types": ["authorization_code"], "response_types": ["code"],
        "token_endpoint_auth_method": "none", "application_type": "native", "scope": scope})


class Flow:
    """One authorization request, played as the browser: the login form, the consent screen if shown.
    `callback` holds the parameters of the redirect back to the client, or None when Keycloak answered
    with a page of its own (status and text kept)."""

    def __init__(self, found, client_id, *, user="dara", redirect_uri=REDIRECT_URI, pkce=True, authority=None,
                 scope=None):
        resource, server = found
        self.verifier = secrets.token_urlsafe(48)
        self.state = secrets.token_urlsafe(16)
        query = {"response_type": "code", "client_id": client_id, "redirect_uri": redirect_uri,
                 "scope": scope or " ".join(resource["scopes_supported"]), "state": self.state,
                 "resource": resource["resource"]}
        if pkce:
            query["code_challenge"] = base64.urlsafe_b64encode(
                hashlib.sha256(self.verifier.encode()).digest()).rstrip(b"=").decode()
            query["code_challenge_method"] = "S256"
        endpoint = server["authorization_endpoint"]
        if authority is not None:
            endpoint = endpoint.replace(urlsplit(endpoint).netloc, authority, 1)
        self.callback, self.status, self.text = None, None, ""
        with httpx.Client(timeout=15) as browser:
            page = browser.get(endpoint + "?" + urlencode(query))
            self.status, self.text = page.status_code, page.text
            form = re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', page.text)
            if form is None:
                if page.status_code == 302:
                    self._back(page.headers["location"])
                return
            # Keycloak's cookies are marked Secure; over plain http on localhost they are sent back by hand.
            cookies = "; ".join(c.split(";", 1)[0] for c in page.headers.get_list("set-cookie"))
            browser.cookies.clear()
            answer = browser.post(html.unescape(form.group(1)), headers={"Cookie": cookies},
                                  data={"username": user, "password": f"{user}-local-only", "credentialId": ""})
            assert answer.status_code == 302, f"sign-in failed: {answer.status_code}"
            location = urljoin(endpoint, answer.headers["location"])
            if "/login-actions/required-action" in location:          # the consent screen
                consent = browser.get(location, headers={"Cookie": cookies})
                action = re.search(r'<form[^>]*action="([^"]+)"[^>]*method="POST"', consent.text)
                code = re.search(r'name="code" value="([^"]*)"', consent.text)
                answer = browser.post(urljoin(endpoint, html.unescape(action.group(1))), headers={"Cookie": cookies},
                                      data={"code": code.group(1), "accept": "Yes"})
                assert answer.status_code == 302, f"consent failed: {answer.status_code}"
                location = answer.headers["location"]
            self._back(location)

    def _back(self, location):
        assert location.startswith(REDIRECT_URI) or "error" in location, location
        self.callback = {k: v[0] for k, v in parse_qs(urlsplit(location).query).items()}


def scope_of(found, *extra):
    """What the server lists as its scopes (the spec's default for a client), plus any extra ones that exist
    from Section 6 on (a server that lists only `ledgergate` has no other scope to ask for)."""
    listed = found[0]["scopes_supported"]
    return " ".join(listed + [s for s in extra if "accounts:read" in listed])


def token_for(found, client_id, **options):
    """Sign in through the given client and return the access token, checking the response first."""
    resource, server = found
    flow = Flow(found, client_id, **options)
    assert flow.callback is not None, f"no redirect to the client: {flow.status} {flow.text[:200]}"
    assert flow.callback.get("iss") == server["issuer"], "RFC 9207: the response names another issuer"
    assert flow.callback.get("state") == flow.state
    assert "code" in flow.callback, flow.callback
    reply = httpx.post(server["token_endpoint"], timeout=15, data={
        "grant_type": "authorization_code", "code": flow.callback["code"], "redirect_uri": REDIRECT_URI,
        "client_id": client_id, "code_verifier": flow.verifier, "resource": resource["resource"]})
    assert reply.status_code == 200, reply.text
    return reply.json()["access_token"]


def tools_list(base, token):
    with httpx.Client(base_url=base, timeout=15, headers={"Authorization": f"Bearer {token}"}) as client:
        return rpc(client, "tools/list")


def refused_without_redirect(flow):
    """CIMD draft 6.1: when the document cannot be used, Keycloak does not send the user back to the client."""
    assert flow.callback is None, f"Keycloak redirected to the client: {flow.callback}"
    assert flow.status == 400, flow.status


# 1
def test_the_authorization_server_offers_three_routes_and_names_itself(found):
    _, server = found
    assert server.get("client_id_metadata_document_supported") is True
    assert server.get("registration_endpoint", "").startswith(server["issuer"])
    assert server.get("authorization_response_iss_parameter_supported") is True


# 2
def test_a_pre_registered_client_reaches_ledgergate(base, found):
    token = token_for(found, "ledgergate-lab")
    assert claims(token)["azp"] == "ledgergate-lab"
    assert tools_list(base, token).status_code == 200


# 3
def test_a_client_known_by_its_metadata_document_reaches_ledgergate(base, found):
    token = token_for(found, CIMD_CLIENT_ID)
    assert claims(token)["azp"] == CIMD_CLIENT_ID
    assert claims(token)["aud"] == found[0]["resource"]
    assert tools_list(base, token).status_code == 200


# 4
def test_a_copied_metadata_document_is_refused(found):
    # The document at this URL says it belongs to another URL: client_id must match exactly.
    refused_without_redirect(Flow(found, COPIED_CIMD_CLIENT_ID))


# 5
def test_a_redirect_uri_that_is_not_in_the_metadata_document_is_refused(found):
    refused_without_redirect(Flow(found, CIMD_CLIENT_ID, redirect_uri="http://127.0.0.1:9999/elsewhere"))


# 6
def test_a_dynamically_registered_client_reaches_ledgergate(base, found):
    registration = register(found[1], scope=scope_of(found))
    assert registration.status_code == 201, registration.text
    client_id = registration.json()["client_id"]
    token = token_for(found, client_id)
    assert claims(token)["azp"] == client_id
    assert tools_list(base, token).status_code == 200


# 7
def test_registration_refuses_a_redirect_uri_off_this_machine(found):
    registration = register(found[1], redirect_uris=["https://budget-helper.example/callback"])
    assert 400 <= registration.status_code < 500, registration.text
    assert "client_id" not in registration.text


# 8
@pytest.mark.parametrize("route", ["cimd", "dcr"])
def test_a_client_the_bank_did_not_set_up_must_use_pkce(found, route):
    client_id = CIMD_CLIENT_ID if route == "cimd" else register(found[1], scope=scope_of(found)).json()["client_id"]
    flow = Flow(found, client_id, pkce=False)
    assert flow.callback is not None and flow.callback.get("error") == "invalid_request", flow.callback
    assert "code" not in flow.callback


# 9
def test_a_confirmation_belongs_to_the_client_it_was_asked_through(base, found):
    payment = {"customer_id": "C-1004", "from_account_id": "A-2006", "to_account_id": "A-2007",
               "amount": "1.00", "reference": "Contract test s05", "idempotency_key": f"ct-s05-{time.time_ns()}"}
    answer = {"inputResponses": {"confirm": {"action": "accept", "content": {"confirm": True}}}}
    # Section 6: a payment needs payments:write, so both tokens ask for it (when the server has that scope).
    pay_scope = scope_of(found, "payments:write")
    lab = token_for(found, "ledgergate-lab", scope=pay_scope)
    helper = token_for(found, CIMD_CLIENT_ID, scope=pay_scope)                           # the same user, Dara
    assert claims(lab)["sub"] == claims(helper)["sub"]
    with httpx.Client(base_url=base, timeout=15, headers={"Authorization": f"Bearer {lab}"}) as through_lab, \
            httpx.Client(base_url=base, timeout=15, headers={"Authorization": f"Bearer {helper}"}) as through_helper:
        state = call_tool(through_helper, "make_payment", payment, capabilities=FORM).json()["result"]["requestState"]
        other = call_tool(through_lab, "make_payment", payment, capabilities=FORM,
                          extra=answer | {"requestState": state}).json()
        same = call_tool(through_helper, "make_payment", payment, capabilities=FORM,
                         extra=answer | {"requestState": state}).json()
    assert other["error"]["code"] == -32602
    assert other["error"]["message"] == "Invalid or expired requestState"
    assert same["result"]["structuredContent"]["status"] == "completed"


# 10
def test_every_authorization_response_names_its_issuer_and_another_address_names_another(found):
    _, server = found
    error = Flow(found, "ledgergate-lab", pkce=False)            # an error response carries iss too
    assert error.callback["error"] == "invalid_request"
    assert error.callback["iss"] == server["issuer"]
    other = Flow(found, "ledgergate-lab", authority=f"127.0.0.1:{httpx.URL(server['issuer']).port}")
    # What a client sees in a mix-up: a response from an issuer it did not send the request to.
    assert other.callback["iss"] != server["issuer"]
    assert other.callback["iss"] == server["issuer"].replace("//localhost:", "//127.0.0.1:", 1)
