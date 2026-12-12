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


def test_a_production_problem_stops_the_server_before_it_listens(monkeypatch):
    # 10.2: the check runs when the server module loads, before uvicorn listens. The rules are the lab;
    # this test only shows that any problem they find stops the start, and that it is printed.
    import importlib
    import sys

    monkeypatch.setattr(settings, "production_problems", lambda **_: ["LEDGERGATE_AUTH_ISSUER must start with https://"])
    loaded = sys.modules.pop("ledgergate.server", None)
    try:
        with pytest.raises(SystemExit) as stop:
            importlib.import_module("ledgergate.server")
    finally:
        sys.modules.pop("ledgergate.server", None)
        if loaded is not None:
            sys.modules["ledgergate.server"] = loaded
    assert "LedgerGate will not start in production" in str(stop.value)
    assert "LEDGERGATE_AUTH_ISSUER must start with https://" in str(stop.value)


@pytest.fixture
def signals(monkeypatch):
    """A DrainingServer whose underlying uvicorn stop is recorded instead of run; the drain shortened to 0.3 s."""
    import time

    import uvicorn

    monkeypatch.setattr(lifecycle, "_draining", type(lifecycle._draining)())
    monkeypatch.setattr(lifecycle, "DRAIN_SECONDS", 0.3)
    stops = []
    monkeypatch.setattr(uvicorn.Server, "handle_exit", lambda self, sig, frame: stops.append(time.monotonic()))
    return lifecycle.DrainingServer(uvicorn.Config(app=None)), stops


def test_on_sigterm_readiness_turns_at_once_and_the_server_stops_only_after_the_drain(signals):
    import signal
    import time

    server, stops = signals
    began = time.monotonic()
    server.handle_exit(signal.SIGTERM, None)
    assert not lifecycle.ready()              # 503 at once: the platform stops sending new work
    assert stops == []                        # but the server keeps serving for the drain
    time.sleep(0.6)
    assert len(stops) == 1 and stops[0] - began >= 0.3


def test_a_second_signal_stops_at_once(signals):
    import signal

    server, stops = signals
    server.handle_exit(signal.SIGTERM, None)
    server.handle_exit(signal.SIGINT, None)
    assert len(stops) == 1                    # no second wait


# Capstone F-3 (lecture 3.6): a confirmation must expire quickly, in every environment the repo describes.
def test_no_compose_file_makes_a_confirmation_last_longer_than_five_minutes():
    from pathlib import Path

    for path in sorted(Path(__file__).parent.parent.glob("compose*.yaml")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if "LEDGERGATE_REQUEST_STATE_TTL_SECONDS:" in line:
                value = line.split(":", 1)[1].strip().strip('"')
                assert float(value) <= settings.MAX_REQUEST_STATE_TTL_SECONDS, (path.name, line)


def test_production_refuses_a_long_confirmation_window():
    problems = settings.production_problems(
        {"LEDGERGATE_ENV": "production", "LEDGERGATE_AUTH_ISSUER": "https://issuer.example/realms/ledgergate",
         "LEDGERGATE_RESOURCE_URL": "https://ledgergate.example/mcp", "LEDGERGATE_REQUEST_STATE_TTL_SECONDS": "86400"},
        request_state_secret=SECRET)
    assert problems == ["LEDGERGATE_REQUEST_STATE_TTL_SECONDS must be at most 300 seconds"]


# Capstone F-4 (lectures 8.7 and 10.2): plain-HTTP fetches are for the lab's sites, never for production.
def test_production_refuses_plain_http_fetches():
    problems = settings.production_problems(
        {"LEDGERGATE_ENV": "production", "LEDGERGATE_AUTH_ISSUER": "https://issuer.example/realms/ledgergate",
         "LEDGERGATE_RESOURCE_URL": "https://ledgergate.example/mcp", "LEDGERGATE_ALLOW_HTTP_FETCH": "true"},
        request_state_secret=SECRET)
    assert problems == ["LEDGERGATE_ALLOW_HTTP_FETCH must not be true in production"]


def test_the_production_overlay_takes_back_the_labs_plain_http_setting():
    from pathlib import Path

    overlay = (Path(__file__).parent.parent / "compose.prod.yaml").read_text(encoding="utf-8")
    assert "LEDGERGATE_ALLOW_HTTP_FETCH: !reset null" in overlay


# Capstone F-5 (lecture 11.3): the gateway's limits are enforced unless an operator switches them off at run time.
def test_the_gateway_starts_with_its_limits_enforced():
    from pathlib import Path

    envoy = (Path(__file__).parent.parent / "gateway" / "envoy.yaml").read_text(encoding="utf-8")
    defaults = envoy[envoy.index("- name: defaults"):envoy.index("- name: admin")]
    assert "gateway.limits.enforced" not in defaults, defaults
    assert "default_value: { numerator: 100, denominator: HUNDRED }" in envoy


# Final pass (S10-#18): the boundary of the request-state secret's length (MIN_SECRET_LENGTH = 32).
@pytest.mark.parametrize(("length", "refused"), [(31, True), (32, False)])
def test_the_secret_must_have_at_least_32_characters(length, refused):
    env = {"LEDGERGATE_ENV": "production", "LEDGERGATE_AUTH_ISSUER": "https://issuer.example/realms/ledgergate",
           "LEDGERGATE_RESOURCE_URL": "https://ledgergate.example/mcp"}
    problems = settings.production_problems(env, request_state_secret="x" * length)
    assert any("LEDGERGATE_REQUEST_STATE_SECRET" in p for p in problems) is refused
    assert settings.MIN_SECRET_LENGTH == 32
