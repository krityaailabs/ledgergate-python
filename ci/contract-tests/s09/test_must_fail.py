"""Section 9.6: requests LedgerGate must refuse, one row per forged or misplaced token, over HTTP.

Sections 4 to 8 already refuse no token, a changed payload, another audience, another issuer, an expired token,
a missing scope, another customer's data, a reused confirmation and a foreign Origin (folders s04 to s08).
These rows add the forgeries a token check gets wrong when it trusts the token to say how to check it:
no signature at all, a key nobody published, the public key used as a shared secret, and a token sent where
LedgerGate's metadata says tokens do not go. Each starts from a real token Keycloak issued for LedgerGate,
so the only thing wrong with it is the forgery.
"""

import base64
import hashlib
import hmac
import json

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from conftest import challenge, discover, rpc, sign_in

METADATA_PATH = "/.well-known/oauth-protected-resource/mcp"


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def part(value: dict) -> str:
    return b64(json.dumps(value, separators=(",", ":")).encode())


def unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


@pytest.fixture(scope="module")
def base(http):
    return str(http.base_url).rstrip("/")


@pytest.fixture(scope="module")
def anonymous(base):
    with httpx.Client(base_url=base, timeout=15) as client:
        yield client


@pytest.fixture(scope="module")
def found(base):
    return discover(base + METADATA_PATH, base + "/mcp")


@pytest.fixture(scope="module")
def token(found):
    """A real token Keycloak issued for LedgerGate."""
    return sign_in(*found, "dara", "dara-local-only")


@pytest.fixture(scope="module")
def real(token):
    """The real token's header and claims, decoded, and its signature."""
    header, claims, signature = token.split(".")
    return json.loads(unb64(header)), json.loads(unb64(claims)), signature


@pytest.fixture(scope="module")
def keycloak_public_key(found, real):
    keys = httpx.get(found[1]["jwks_uri"], timeout=15).json()["keys"]
    jwk = next(k for k in keys if k["kid"] == real[0]["kid"])
    numbers = rsa.RSAPublicNumbers(int.from_bytes(unb64(jwk["e"]), "big"), int.from_bytes(unb64(jwk["n"]), "big"))
    return numbers.public_key()


def tools_list(client, token, *, where="header"):
    if where == "header":
        return rpc(client, "tools/list", headers={"Authorization": f"Bearer {token}"})
    return client.post(f"/mcp?access_token={token}", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list",
                       "params": {}}, headers={"MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "tools/list",
                                               "Accept": "application/json, text/event-stream"})


def refused(response):
    assert response.status_code == 401, response.text[:200]
    return challenge(response)


def test_the_real_token_is_accepted(anonymous, token):
    assert tools_list(anonymous, token).status_code == 200


def test_no_signature_alg_none_is_refused(anonymous, real):
    header, claims, _ = real
    params = refused(tools_list(anonymous, f"{part(header | {'alg': 'none'})}.{part(claims)}."))
    assert params.get("error") == "invalid_token"


def test_a_key_nobody_published_is_refused(anonymous, real):
    header, claims, _ = real
    attacker = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    signing_input = f"{part(header)}.{part(claims)}".encode()     # Keycloak's own kid, the attacker's key
    signature = attacker.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    params = refused(tools_list(anonymous, f"{signing_input.decode()}.{b64(signature)}"))
    assert params.get("error") == "invalid_token"


def test_the_public_key_as_a_shared_secret_is_refused(anonymous, real, keycloak_public_key):
    header, claims, _ = real
    pem = keycloak_public_key.public_bytes(serialization.Encoding.PEM,
                                           serialization.PublicFormat.SubjectPublicKeyInfo)
    signing_input = f"{part(header | {'alg': 'HS256'})}.{part(claims)}".encode()
    signature = hmac.new(pem, signing_input, hashlib.sha256).digest()
    params = refused(tools_list(anonymous, f"{signing_input.decode()}.{b64(signature)}"))
    assert params.get("error") == "invalid_token"


def test_a_token_in_the_address_is_not_read(anonymous, token):
    # The server's metadata lists only "header" in bearer_methods_supported (RFC 9728); a token in the
    # query string is not looked at, so the request counts as one with no token at all.
    assert anonymous.get(METADATA_PATH).json()["bearer_methods_supported"] == ["header"]
    params = refused(tools_list(anonymous, token, where="query"))
    assert "error" not in params
