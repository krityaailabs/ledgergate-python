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
