"""Who is calling: LedgerGate serves a request only with an access token its authorization server issued.

The authorization server is Keycloak (realm "ledgergate"). It signs each access token with a private key;
LedgerGate checks the signature with the public keys Keycloak publishes (the JWKS), then the claims.
"""

import logging
import os

import anyio
import jwt
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken

log = logging.getLogger("ledgergate.auth")

# The address clients see for the authorization server. Tokens carry it in "iss".
ISSUER = os.environ.get("LEDGERGATE_AUTH_ISSUER", "http://localhost:8180/realms/ledgergate")
# This server's own address. Tokens issued for LedgerGate carry it in "aud".
RESOURCE = os.environ.get("LEDGERGATE_RESOURCE_URL", "http://localhost:8080/mcp")
# Where to fetch Keycloak's public keys. In compose this is an address on the compose network.
JWKS_URL = os.environ.get("LEDGERGATE_JWKS_URL", f"{ISSUER}/protocol/openid-connect/certs")


class KeysUnavailable(Exception):
    """Keycloak's key set could not be fetched. The token may be fine: this is our failure, not the client's."""

CLOCK_SKEW_SECONDS = 10      # the same on both tracks


class JwtVerifier:
    """Checks an access token. Implements the SDK's TokenVerifier: a token in, an AccessToken or None out."""

    def __init__(self, issuer: str, audience: str, jwks_url: str) -> None:
        self.issuer = issuer
        self.audience = audience
        # Fetches the key set once, caches it, and fetches again when a token names a key it has not seen.
        self.keys = jwt.PyJWKClient(jwks_url)

    async def verify_token(self, token: str) -> AccessToken | None:
        try:
            claims = await anyio.to_thread.run_sync(self.check, token)   # the key fetch blocks
        except jwt.PyJWKClientConnectionError as cause:                  # Keycloak down or unreachable
            log.error("Cannot fetch the key set from %s: %s", JWKS_URL, cause)
            raise KeysUnavailable from cause
        except jwt.PyJWTError as refused:
            log.info("Refused an access token: %s", refused)            # the reason, never the token
            return None
        return AccessToken(token=token, client_id=claims.get("azp", ""), scopes=claims.get("scope", "").split(),
                           expires_at=claims["exp"], subject=claims["sub"], claims=claims)

    def check(self, token: str) -> dict:
        """Every check, or a PyJWTError that says which one failed."""
        key = self.keys.get_signing_key_from_jwt(token)       # the public key named by the token's "kid"
        return jwt.decode(
            token,
            key.key,
            algorithms=["RS256"],          # signature: only what Keycloak uses; never "none", never HS256
            issuer=self.issuer,            # issuer: exactly our authorization server
            leeway=CLOCK_SKEW_SECONDS,     # expiry: "exp" in the past (beyond the skew) is refused
            # TODO(lab s04): check the audience. Pass audience=self.audience, require "aud", and remove
            # "verify_aud": False. Until then a token issued for any other server is accepted here.
            options={"require": ["exp", "iss", "sub"], "verify_aud": False},
        )


def signed_in_subject() -> str | None:
    """The "sub" of the token on the current request, or None when the request carried no token."""
    token = get_access_token()
    return token.subject if token is not None else None
