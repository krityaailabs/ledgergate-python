"""The lab s05 client helper (labs/s05/connect.py): the parts that need no running Keycloak."""

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("connect", ROOT / "labs" / "s05" / "connect.py")
connect = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(connect)
REALM = json.loads((ROOT / "keycloak" / "ledgergate-realm.json").read_text(encoding="utf-8"))
ISSUER = "http://localhost:8180/realms/ledgergate"


def test_a_pre_registered_client_id_belongs_to_one_authorization_server() -> None:
    # The spec's Authorization Server Binding: a client ID is kept with the issuer that gave it out.
    assert connect.PRE_REGISTERED == {ISSUER: "ledgergate-lab"}


def test_the_pre_registered_client_is_set_up_for_the_helper() -> None:
    client = next(c for c in REALM["clients"] if c["clientId"] == "ledgergate-lab")
    assert client["publicClient"] is True                       # no secret on a learner's laptop
    assert connect.REDIRECT_URI in client["redirectUris"]       # exact, no wildcard
    assert client["attributes"]["pkce.code.challenge.method"] == "S256"


# --- Section 5.3: Client ID Metadata Documents ------------------------------------------------------------

def _document(name: str) -> dict:
    return json.loads((ROOT / "client-site" / name).read_text(encoding="utf-8"))


def test_the_cimd_document_is_valid_for_its_own_url() -> None:
    document = _document("budget-helper.json")
    # The URL is the client ID: client-site serves this folder, so the file name is the URL's path.
    assert connect.CIMD_CLIENT_ID == "http://client-site/budget-helper.json"
    assert document["client_id"] == connect.CIMD_CLIENT_ID          # exactly, character for character
    assert {"client_id", "client_name", "redirect_uris"} <= document.keys()
    assert document["redirect_uris"] == [connect.REDIRECT_URI]
    assert document["token_endpoint_auth_method"] == "none"         # public: the document is public too
    assert not {"client_secret", "client_secret_expires_at"} & document.keys()


def test_the_copied_document_names_another_url() -> None:
    copied = _document("copied-budget-helper.json")
    assert copied["client_id"] != "http://client-site/copied-budget-helper.json"


def test_keycloak_fetches_documents_only_from_client_site() -> None:
    policy = next(p for p in REALM["clientPolicies"]["policies"] if p["name"] == "client-id-metadata-documents")
    condition = policy["conditions"][0]["configuration"]
    assert condition["client-id-uri-allow-permitted-domains"] == ["client-site"]
    assert policy["profiles"] == ["client-id-metadata-documents"]


def test_every_client_must_use_pkce_with_s256() -> None:
    policy = next(p for p in REALM["clientPolicies"]["policies"] if p["name"] == "pkce-s256")
    assert policy["conditions"] == [{"condition": "any-client", "configuration": {}}]


# --- Section 5.4: Dynamic Client Registration, and the order a client tries the routes in --------------------

FULL = {"client_id_metadata_document_supported": True, "registration_endpoint": "http://as.example/register"}
OTHER = "http://as.example/realms/other"         # an authorization server the helper has no client ID for


@pytest.mark.parametrize(("issuer", "server", "route"), [
    (ISSUER, FULL, "pre-registered"),                                             # 1. pre-registered, if we have one
    (OTHER, FULL, "cimd"),                                                        # 2. CIMD, if advertised
    (OTHER, {"registration_endpoint": "http://as.example/register"}, "dcr"),     # 3. DCR, the deprecated fallback
    (OTHER, FULL | {"client_id_metadata_document_supported": False}, "dcr"),
    (OTHER, {}, None),                                                            # 4. ask the user
])
def test_routes_are_tried_in_the_spec_order(issuer: str, server: dict, route: str | None) -> None:
    assert connect.choose_route(issuer, server) == route


def test_anonymous_registration_is_open_only_for_loopback_redirects() -> None:
    policies = {(c["subType"], c["providerId"]): c["config"] for c in
                REALM["components"]["org.keycloak.services.clientregistration.policy.ClientRegistrationPolicy"]}
    assert policies["anonymous", "trusted-hosts"] == {
        "host-sending-registration-request-must-match": ["false"], "client-uris-must-match": ["true"],
        "trusted-hosts": ["127.0.0.1"]}
    assert policies["anonymous", "allowed-client-templates"]["allowed-client-scopes"] == [
        "ledgergate", "accounts:read", "payments:write"]
    assert ("anonymous", "consent-required") in policies       # the user is asked about every new client


# --- Section 6.5: the step-up helper (labs/s06/connect.py) -------------------------------------------------

_spec6 = importlib.util.spec_from_file_location("connect6", ROOT / "labs" / "s06" / "connect.py")
connect6 = importlib.util.module_from_spec(_spec6)
_spec6.loader.exec_module(connect6)


def test_a_challenge_is_read_into_its_parameters() -> None:
    header = ('Bearer error="insufficient_scope", scope="ledgergate payments:write", '
              'resource_metadata="http://localhost:8080/.well-known/oauth-protected-resource/mcp"')
    assert connect6.challenge_params(header) == {
        "error": "insufficient_scope", "scope": "ledgergate payments:write",
        "resource_metadata": "http://localhost:8080/.well-known/oauth-protected-resource/mcp"}


def test_the_helper_retries_a_few_times_at_most() -> None:
    assert connect6.MAX_STEP_UPS == 2          # the spec: "a few times at most"


def test_every_helper_user_is_a_realm_user_with_that_customer() -> None:
    # Service accounts (Section 7) are not people; the helper signs in people only.
    users = {u["username"]: u["attributes"]["customer_id"][0] for u in REALM["users"]
             if "serviceAccountClientId" not in u}
    assert {name: row[0] for name, row in connect6.USERS.items()} == users
