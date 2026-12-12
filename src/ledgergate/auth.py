"""Who is calling: LedgerGate serves a request only with an access token its authorization server issued.

The authorization server is Keycloak (realm "ledgergate"). It signs each access token with a private key;
LedgerGate checks the signature with the public keys Keycloak publishes (the JWKS), then the claims.
"""

import logging
import os
from urllib.parse import urlsplit

import anyio
import jwt
from mcp.server.auth.middleware.auth_context import auth_context_var, get_access_token
from mcp.server.auth.middleware.bearer_auth import AuthenticatedUser
from mcp.server.auth.provider import AccessToken
from starlette.authentication import AuthCredentials
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

from ledgergate.modern_only import parse_body, read_body, replay_body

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
# What a client asks for when it knows nothing else (the minimal set; payments come later, by step-up).
# "ledgergate" puts LedgerGate in the token's audience (Keycloak realm); "accounts:read" lets it read accounts.
SCOPES = ["ledgergate", "accounts:read"]
# The scope each tool needs, besides "ledgergate". A tool that is not listed needs only "ledgergate".
# No scope implies another: there is no hierarchy, so "payments:write" does not let you read.
TOOL_SCOPES = {
    "list_accounts": "accounts:read",
    "list_transactions": "accounts:read",
    "get_account": "accounts:read",
    "list_cards": "accounts:read",
    "read_payment_request": "accounts:read",     # Section 8: it fetches a link for a signed-in customer
    "get_statement": "accounts:read",            # release 1.0: a customer's statement is account data
    "make_payment": "payments:write",
}


def metadata_url(resource: str) -> str:
    """RFC 9728 3.1: the well-known string goes between the host and the path of our address."""
    parts = urlsplit(resource)
    return f"{parts.scheme}://{parts.netloc}/.well-known/oauth-protected-resource{parts.path.rstrip('/')}"


METADATA_URL = metadata_url(RESOURCE)
START_SCOPE = " ".join(SCOPES)                       # the 401 names it: the scopes to start with
INVALID_TOKEN = "Invalid or expired access token"   # one text for every refused token; the reason is logged
# When Keycloak's keys cannot be fetched: 503, no challenge (the token is not at fault). Same bytes on both tracks.
UNAVAILABLE = (b'{"error":"temporarily_unavailable","error_description":'
               b'"The keys to check access tokens cannot be fetched. Try again later."}')


class JwtVerifier:
    """Checks an access token. Implements the SDK's TokenVerifier: a token in, an AccessToken or None out."""

    def __init__(self, issuer: str, audience: str, jwks_url: str) -> None:
        self.issuer = issuer
        self.audience = audience
        # Fetches the key set once, caches it, and fetches again when a token names a key it has not seen.
        self.keys = jwt.PyJWKClient(jwks_url)

    async def verify_token(self, token: str) -> AccessToken | None:
        access, _ = await self.verify(token)
        return access

    async def verify(self, token: str) -> tuple[AccessToken | None, str]:
        """The token, or None and the reason it was refused (Section 12: counted and logged, never sent back)."""
        try:
            claims = await anyio.to_thread.run_sync(self.check, token)   # the key fetch blocks
        except jwt.PyJWKClientConnectionError as cause:                  # Keycloak down or unreachable
            log.error("Cannot fetch the key set from %s: %s", JWKS_URL, cause)
            raise KeysUnavailable from cause
        except jwt.PyJWTError as refused:
            reason = refusal_reason(refused)
            log.info("Refused an access token: %s", refused,            # the reason, never the token
                     extra={"refusal_reason": reason})
            return None, reason
        return AccessToken(token=token, client_id=claims["azp"], scopes=claims.get("scope", "").split(),
                           expires_at=claims["exp"], subject=claims["sub"], claims=claims), ""

    def check(self, token: str) -> dict:
        """Every check, or a PyJWTError that says which one failed."""
        # The header first, before any key fetch: a token that names another algorithm or no key is refused (401)
        # even while Keycloak's keys cannot be fetched. The same rule on both tracks.
        header = jwt.get_unverified_header(token)
        if header.get("alg") != "RS256":
            raise jwt.InvalidAlgorithmError("The token's algorithm is not allowed")
        if not isinstance(header.get("kid"), str) or not header["kid"]:
            raise jwt.PyJWKClientError("The token names no key")
        key = self.keys.get_signing_key_from_jwt(token)       # the public key named by the token's "kid"
        claims = jwt.decode(
            token,
            key.key,
            algorithms=["RS256"],          # signature: only what Keycloak uses; never "none", never HS256
            issuer=self.issuer,            # issuer: exactly our authorization server
            leeway=CLOCK_SKEW_SECONDS,     # expiry: "exp" in the past (beyond the skew) is refused; "iat" too
            audience=self.audience,        # audience: issued for LedgerGate, not for another server
            options={"require": ["exp", "iss", "aud", "sub"]},
        )
        # As on the Java track: "exp" is a number (PyJWT would accept "1767225600" as a string), "sub" is not empty.
        if isinstance(claims["exp"], bool) or not isinstance(claims["exp"], int | float):
            raise jwt.DecodeError("The exp claim is not a number")
        if not isinstance(claims["sub"], str) or not claims["sub"].strip():
            raise jwt.MissingRequiredClaimError("sub")
        # "azp" names the client; a payment's state is bound to it, so a token without one is refused (both tracks).
        if not isinstance(claims.get("azp"), str) or not claims["azp"].strip():
            raise jwt.MissingRequiredClaimError("azp")
        return claims


def refusal_reason(refused: jwt.PyJWTError) -> str:
    """Which check refused a token, as one word from a fixed list (a metric label and a log field).
    The same words on both tracks: malformed, signature, expired, issuer, audience."""
    if isinstance(refused, jwt.ExpiredSignatureError | jwt.ImmatureSignatureError):
        return "expired"
    if isinstance(refused, jwt.InvalidIssuerError):
        return "issuer"
    if isinstance(refused, jwt.InvalidAudienceError):
        return "audience"
    if isinstance(refused, jwt.MissingRequiredClaimError) and refused.claim in ("aud", "iss"):
        return "audience" if refused.claim == "aud" else "issuer"   # no claim at all: as Java names it
    if isinstance(refused, jwt.InvalidSignatureError | jwt.InvalidAlgorithmError | jwt.PyJWKClientError):
        return "signature"          # a bad signature, a refused algorithm, or a key Keycloak never published
    return "malformed"              # not a JWT, or a required claim missing


def signed_in_subject() -> str | None:
    """The "sub" of the token on the current request, or None when the request carried no token."""
    token = get_access_token()
    return token.subject if token is not None else None


def signed_in_scopes() -> set[str]:
    """The scopes of the token on the current request (empty when there is none)."""
    token = get_access_token()
    return set(token.scopes) if token is not None else set()


def signed_in_customer() -> str | None:
    """The bank customer this sign-in is linked to: the token's "customer_id" claim, put there by Keycloak.
    The customer is never taken from a tool argument. None when the token has no such claim."""
    token = get_access_token()
    claim = (token.claims or {}).get("customer_id") if token is not None else None
    return claim if isinstance(claim, str) and claim else None


def signed_in_client() -> str | None:
    """The client the user signed in with (the token's "azp"), or None when the request carried no token.
    Since Section 5 one user can reach LedgerGate through several clients."""
    token = get_access_token()
    return token.client_id if token is not None else None


class BearerGuard:
    """Lets a request reach /mcp only with a valid access token, and answers every other one with a 401
    a client can act on: where to find our metadata, and, if a token was sent, that it was not accepted.

    The SDK has a guard too, but it cannot tell a missing token from a bad one, and it says
    error="invalid_token" for both. RFC 6750 3.1: a request with no token gets no error code.
    """

    def __init__(self, app: ASGIApp, verifier: JwtVerifier, path: str = "/mcp") -> None:
        self.app = app
        self.verifier = verifier
        self.path = path

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] != self.path:
            await self.app(scope, receive, send)
            return
        scheme, _, token = Headers(scope=scope).get("authorization", "").partition(" ")
        if scheme.lower() != "bearer":
            self.record(scope, "missing")
            await self.refuse(send, f'Bearer resource_metadata="{METADATA_URL}", scope="{START_SCOPE}"')
            return
        try:
            access, reason = await self.verifier.verify(token.strip())
        except KeysUnavailable:          # our failure, not the client's: do not send it back to sign in
            await send({"type": "http.response.start", "status": 503, "headers": [
                (b"content-type", b"application/json"), (b"retry-after", b"30"),
                (b"content-length", str(len(UNAVAILABLE)).encode())]})
            await send({"type": "http.response.body", "body": UNAVAILABLE})
            return
        if access is None:
            self.record(scope, reason)
            await self.refuse(send, f'Bearer error="invalid_token", error_description="{INVALID_TOKEN}", '
                                    f'resource_metadata="{METADATA_URL}", scope="{START_SCOPE}"')
            return
        user = AuthenticatedUser(access)
        scope["user"], scope["auth"] = user, AuthCredentials(access.scopes)
        signed_in = auth_context_var.set(user)        # what get_access_token() and the SDK read
        try:
            await self.app(scope, receive, send)
        finally:
            auth_context_var.reset(signed_in)

    @staticmethod
    def record(scope: Scope, reason: str) -> None:
        """Section 12: count the refusal by reason. Not an audit record: the caller has no verified identity, and
        one record per anonymous request would let anyone fill the audit volume (and payments need it to work)."""
        from ledgergate import telemetry

        telemetry.count_refusal(reason, 401)

    @staticmethod
    async def refuse(send: Send, challenge: str) -> None:
        await send({"type": "http.response.start", "status": 401,
                    "headers": [(b"www-authenticate", challenge.encode()), (b"content-length", b"0")]})
        await send({"type": "http.response.body", "body": b""})


class ScopeGuard:
    """A tool call needs the scope its tool needs. Without it: 403 and a challenge that names the scope.

    Runs after the token check (BearerGuard) and after the protocol checks (ModernOnly), so the tool name
    it reads is one the server knows. MCP 2026-07-28 (authorization, runtime insufficient scope): 403 with
    error="insufficient_scope", the scopes the operation needs, and where the metadata is (RFC 6750 3.1).
    Every request is checked, including the retry of a call that asked the user a question.
    """

    def __init__(self, app: ASGIApp, tool_scopes: dict[str, str], path: str = "/mcp") -> None:
        self.app = app
        self.tool_scopes = tool_scopes
        self.path = path

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] != self.path or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return
        body = await read_body(receive)
        request = parse_body(body)
        params = request.get("params")
        name = params.get("name") if isinstance(params, dict) else None
        if not isinstance(name, str):          # a list or an object as the name is the protocol layer's to refuse
            name = None
        # Every tool call needs "ledgergate", and a listed tool its own scope too (the same rule as the Java track).
        needed = (["ledgergate"] + ([self.tool_scopes[name]] if name in self.tool_scopes else [])
                  if request.get("method") == "tools/call" and name is not None else [])
        missing = [s for s in needed if s not in signed_in_scopes()]
        # A Mcp-Name header that differs from the body is the protocol layer's to refuse (400), not ours.
        named = Headers(scope=scope).get("mcp-name")
        if missing and named == name:
            own = next((s for s in missing if s != "ledgergate"), "ledgergate")   # the text names the tool's own
            challenge = (f'Bearer error="insufficient_scope", scope="{" ".join(needed)}", '
                         f'resource_metadata="{METADATA_URL}", error_description="This tool needs the scope {own}."')
            log.info("Refused %s: the token lacks the scope %s", name, missing, extra={"refusal_reason": "scope"})
            from ledgergate import audit, telemetry

            telemetry.count_refusal("scope", 403)
            await audit.refused_async(name, "scope")
            await send({"type": "http.response.start", "status": 403,
                        "headers": [(b"www-authenticate", challenge.encode()), (b"content-length", b"0")]})
            await send({"type": "http.response.body", "body": b""})
            return
        await self.app(scope, replay_body(body, receive), send)
