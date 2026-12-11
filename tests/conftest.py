"""Point the server at the test key set before anything imports it, and share one in-process client."""

import os

import pytest
from starlette.testclient import TestClient
from tokens import ISSUER, RESOURCE, publish_keys

os.environ["LEDGERGATE_AUTH_ISSUER"] = ISSUER
os.environ["LEDGERGATE_RESOURCE_URL"] = RESOURCE
os.environ["LEDGERGATE_JWKS_URL"] = publish_keys()


@pytest.fixture(autouse=True)
def _audit_file(tmp_path, monkeypatch):
    """Section 12: each test writes its audit records to a file of its own."""
    monkeypatch.setenv("LEDGERGATE_AUDIT_FILE", str(tmp_path / "audit.jsonl"))


@pytest.fixture(scope="session")
def lab_http():
    """One client for the whole run: the app's session manager can start only once per process."""
    from ledgergate.server import app

    with TestClient(app, base_url="http://localhost:8080") as http:
        yield http
