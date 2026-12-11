"""Section 13: operating in production (work/s13/design.md). What the person on call is given.

Every alert names a runbook page in the repo; a third alert watches refused tokens by reason, so a fault that stops
requests before any tool runs (a changed audience, a removed scope) still pages someone; a request with no token at
all, which every client's first request in a sign-in is, never feeds that alert.

Read over HTTP from Prometheus (--prometheus-url). Needs `docker compose -f compose.yaml -f compose.observability.yaml
up`; without that stack the tests skip. Metrics leave the server in batches, so a check waits up to 30 s.
"""

import re
import time

import httpx
import pytest

WAIT_SECONDS = 30
ALERTS = ("ToolErrorRatioHigh", "ToolLatencyHigh", "TokenRefusalsHigh")


@pytest.fixture(scope="module")
def prometheus(request):
    url = request.config.getoption("--prometheus-url")
    try:
        httpx.get(f"{url}/-/ready", timeout=3).raise_for_status()
    except httpx.HTTPError:
        pytest.skip("no observability stack (Prometheus not reachable)")
    return url


def rules(prometheus):
    groups = httpx.get(f"{prometheus}/api/v1/rules", timeout=5).json()["data"]["groups"]
    return {r["name"]: r for g in groups for r in g["rules"] if r.get("type") == "alerting"}


def test_every_alert_names_a_runbook_page(prometheus) -> None:
    loaded = rules(prometheus)
    assert set(ALERTS) <= set(loaded), f"alerts loaded: {sorted(loaded)}"
    for name in ALERTS:
        assert loaded[name]["annotations"].get("runbook_url", "").startswith("runbooks/"), name


def test_the_refusals_alert_is_healthy_and_counts_by_reason_without_missing_tokens(prometheus) -> None:
    rule = rules(prometheus).get("TokenRefusalsHigh")
    assert rule is not None, "no TokenRefusalsHigh alert loaded"
    assert rule["health"] == "ok"
    query = rule["query"].replace(" ", "")
    assert 'reason!="missing"' in query and "sumby(reason)" in query
    assert rule["labels"].get("severity") == "page"


def test_a_bad_token_feeds_the_refusals_alert_and_a_missing_one_does_not(http, prometheus) -> None:
    # Evaluates the loaded rule's own expression, without its threshold, so a rule that counted missing tokens fails.
    rule = rules(prometheus).get("TokenRefusalsHigh")
    assert rule is not None, "no TokenRefusalsHigh alert loaded"
    expression = re.sub(r"\s*>\s*[0-9.]+\s*$", "", rule["query"].strip())
    base = f"{str(http.base_url).rstrip('/')}/mcp"
    headers = {"Content-Type": "application/json"}
    for _ in range(3):
        assert httpx.post(base, json={}, headers=headers, timeout=5).status_code == 401
        assert httpx.post(base, json={}, headers=headers | {"Authorization": "Bearer not-a-token"},
                          timeout=5).status_code == 401
    result = []
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        result = httpx.get(f"{prometheus}/api/v1/query", params={"query": expression}, timeout=5).json()["data"]["result"]
        if any(r["metric"].get("reason") == "malformed" and float(r["value"][1]) > 0 for r in result):
            break
        time.sleep(1)
    reasons = {r["metric"].get("reason") for r in result}
    assert "malformed" in reasons, f"reasons seen: {reasons}"
    assert "missing" not in reasons, "the alert counts requests that carry no token"
