"""Section 10: configuration from the environment, secrets from files, and what production refuses.

One image runs on a laptop, in compose, on Kubernetes and on two clouds. What differs between them comes from
outside the image: environment variables for settings, files for secrets.

A secret is read from an environment variable if one is set, otherwise from a file in the secrets folder
(`LEDGERGATE_SECRETS_DIR`, default /run/secrets). Compose, Kubernetes, Cloud Run and Container Apps can all mount
a secret there as a file, so the value never appears in the container's environment.
"""

import os
from pathlib import Path

# Environment variable -> file name in the secrets folder. The same names on both tracks.
SECRET_FILES = {
    "LEDGERGATE_REQUEST_STATE_SECRET": "request-state",
    "LEDGERGATE_EXCHANGE_SECRET": "exchange-secret",
}
MIN_SECRET_LENGTH = 32
MAX_REQUEST_STATE_TTL_SECONDS = 300   # capstone F-3: a confirmation expires quickly (lecture 3.6)


def environment() -> str:
    """`development` (the default) or `production`."""
    return os.environ.get("LEDGERGATE_ENV", "development").strip().lower()


def secret(name: str) -> str:
    """The environment variable if it is set, otherwise the secret file, otherwise empty."""
    value = os.environ.get(name, "")
    if value:
        return value
    folder = Path(os.environ.get("LEDGERGATE_SECRETS_DIR", "/run/secrets"))
    path = folder / SECRET_FILES[name]
    try:
        return path.read_text(encoding="utf-8").rstrip("\r\n")
    except OSError:
        return ""


def production_problems(env: dict[str, str] | None = None, request_state_secret: str | None = None) -> list[str]:
    """Everything that stops this server from starting in production. Empty in development.

    Lab s10: in production, refuse to start when
      - the request-state secret is missing or shorter than MIN_SECRET_LENGTH characters,
      - LEDGERGATE_AUTH_ISSUER or LEDGERGATE_RESOURCE_URL is missing or does not start with https://,
      - (capstone) a confirmation would last longer than MAX_REQUEST_STATE_TTL_SECONDS.
    One line per problem, naming the setting and never printing a secret's value.
    """
    env = dict(os.environ) if env is None else env
    if env.get("LEDGERGATE_ENV", "development").strip().lower() != "production":
        return []
    if request_state_secret is None:
        request_state_secret = secret("LEDGERGATE_REQUEST_STATE_SECRET")
    problems = []
    if len(request_state_secret) < MIN_SECRET_LENGTH:
        problems.append(f"LEDGERGATE_REQUEST_STATE_SECRET is missing or shorter than {MIN_SECRET_LENGTH} characters"
                        " (set it, or put it in the file request-state in the secrets folder)")
    for name in ("LEDGERGATE_AUTH_ISSUER", "LEDGERGATE_RESOURCE_URL"):
        if not env.get(name, "").startswith("https://"):
            problems.append(f"{name} must start with https://")
    if env.get("LEDGERGATE_ALLOW_HTTP_FETCH", "").strip().lower() == "true":     # capstone F-4: lab sites only
        problems.append("LEDGERGATE_ALLOW_HTTP_FETCH must not be true in production")
    try:
        ttl = float(env.get("LEDGERGATE_REQUEST_STATE_TTL_SECONDS", "120"))
    except ValueError:
        ttl = float("inf")
    if not 0 < ttl <= MAX_REQUEST_STATE_TTL_SECONDS:
        problems.append(f"LEDGERGATE_REQUEST_STATE_TTL_SECONDS must be at most {MAX_REQUEST_STATE_TTL_SECONDS} seconds")
    return problems


def check_production() -> None:
    """Stop at start-up, before the server listens, if production settings are unsafe."""
    problems = production_problems(request_state_secret=secret("LEDGERGATE_REQUEST_STATE_SECRET"))
    if problems:
        raise SystemExit("LedgerGate will not start in production:\n  " + "\n  ".join(problems))
