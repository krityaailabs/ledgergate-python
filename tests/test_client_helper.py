"""The lab s05 client helper (labs/s05/connect.py): the parts that need no running Keycloak."""

import importlib.util
import json
from pathlib import Path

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
