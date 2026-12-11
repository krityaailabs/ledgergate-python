"""Section 10: secrets from files, readiness during shutdown, and the drain."""

import pytest
from starlette.testclient import TestClient

from ledgergate import lifecycle, settings

SECRET = "x" * 48


def test_a_secret_comes_from_its_environment_variable(monkeypatch, tmp_path):
    monkeypatch.setenv("LEDGERGATE_REQUEST_STATE_SECRET", "from-env")
    monkeypatch.setenv("LEDGERGATE_SECRETS_DIR", str(tmp_path))
    (tmp_path / "request-state").write_text("from-file\n")
    assert settings.secret("LEDGERGATE_REQUEST_STATE_SECRET") == "from-env"


def test_without_the_variable_a_secret_comes_from_its_file_without_the_newline(monkeypatch, tmp_path):
    monkeypatch.delenv("LEDGERGATE_EXCHANGE_SECRET", raising=False)
    monkeypatch.setenv("LEDGERGATE_SECRETS_DIR", str(tmp_path))
    (tmp_path / "exchange-secret").write_text("from-file\n")
    assert settings.secret("LEDGERGATE_EXCHANGE_SECRET") == "from-file"


def test_a_missing_secret_is_empty(monkeypatch, tmp_path):
    monkeypatch.delenv("LEDGERGATE_REQUEST_STATE_SECRET", raising=False)
    monkeypatch.setenv("LEDGERGATE_SECRETS_DIR", str(tmp_path))
    assert settings.secret("LEDGERGATE_REQUEST_STATE_SECRET") == ""


def test_readiness_is_up_without_a_token_then_out_of_service_once_draining(monkeypatch):
    from ledgergate.server import app

    http = TestClient(app, base_url="http://localhost:8080")
    assert http.get("/readyz").status_code == 200
    assert http.get("/readyz").json() == {"status": "UP"}
    monkeypatch.setattr(lifecycle, "_draining", type(lifecycle._draining)())
    lifecycle.start_draining()
    response = http.get("/readyz")
    assert (response.status_code, response.json()) == (503, {"status": "OUT_OF_SERVICE"})
    assert http.get("/healthz").status_code == 200        # alive, just not taking new work


def test_the_drain_and_the_shutdown_fit_inside_the_shortest_grace_period():
    # Cloud Run sends SIGKILL 10 s after SIGTERM (Section 10.4); the same defaults on both tracks.
    assert (lifecycle.DRAIN_SECONDS, lifecycle.SHUTDOWN_TIMEOUT_SECONDS) == (3, 5)
    assert lifecycle.DRAIN_SECONDS + lifecycle.SHUTDOWN_TIMEOUT_SECONDS < 10


@pytest.mark.parametrize("env", [{}, {"LEDGERGATE_ENV": "development"}])
def test_development_has_no_production_rules(env):
    assert settings.production_problems(env, request_state_secret="") == []


def test_an_old_handshake_with_no_modern_headers_is_told_the_supported_versions():
    # 10.9: an old client opens with initialize and sends none of the 2026-07-28 headers.
    from ledgergate.modern_only import ModernOnly

    old = {"jsonrpc": "2.0", "id": 8, "method": "initialize",
           "params": {"protocolVersion": "2025-11-25", "capabilities": {},
                      "clientInfo": {"name": "old", "version": "1"}}}
    error = ModernOnly(app=None, tool_names=[])._check(None, old)
    assert error["code"] == -32022
    assert error["data"] == {"supported": ["2026-07-28"], "requested": "2025-11-25"}
    assert "supported protocol versions: 2026-07-28" in error["message"]
