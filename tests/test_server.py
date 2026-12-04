"""In-process smoke tests for the preview server."""

from starlette.testclient import TestClient

from ledgergate.bank.branches import BRANCHES
from ledgergate.server import app


def test_health_route() -> None:
    # No "with": the health route needs no MCP session manager, which can start only once per process.
    response = TestClient(app, base_url="http://localhost:8080").get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "server": "ledgergate", "version": "0.1.0"}


def test_branch_data_is_keyed_by_its_own_code() -> None:
    assert all(code == branch.branch_code for code, branch in BRANCHES.items())
