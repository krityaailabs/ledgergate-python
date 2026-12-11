"""Section 12: observability (work/s12/design.md). What LedgerGate tells the people who run it.

A tool call sent with trace context in its _meta makes one SERVER span in that trace, named after the method and
the tool; a tool error is counted under error.type "tool_error" although the HTTP status is 200; the Cards call
joins the same trace; refusals are counted by reason; no metric label names a customer or an account.

Read over HTTP from the observability stack: Jaeger (--jaeger-url, its v3 API) and Prometheus (--prometheus-url).
Needs --sign-in and `docker compose -f compose.yaml -f compose.observability.yaml up`; without that stack the
tests skip. Spans and metrics leave the server in batches, so each check waits up to 30 s.
"""

import re
import secrets
import time

import httpx
import pytest

from conftest import meta, rpc

WAIT_SECONDS = 30
CALLER_FAULTS = "-32700|-32600|-32601|-32602|-32002"


@pytest.fixture(scope="module")
def jaeger(request):
    url = request.config.getoption("--jaeger-url")
    try:
        httpx.get(f"{url}/api/v3/services", timeout=3).raise_for_status()
    except httpx.HTTPError:
        pytest.skip("no observability stack (Jaeger not reachable)")
    return url


@pytest.fixture(scope="module")
def prometheus(request, jaeger):
    return request.config.getoption("--prometheus-url")


def traced_call(http, tool, arguments):
    """A tool call that starts a trace of its own: our span id is the parent the server must use."""
    trace_id, parent_id = secrets.token_hex(16), secrets.token_hex(8)
    params = {"name": tool, "arguments": arguments,
              "_meta": meta() | {"traceparent": f"00-{trace_id}-{parent_id}-01"}}
    reply = rpc(http, "tools/call", params, name=tool, with_meta=False)
    return reply, trace_id, parent_id


def spans_of(jaeger, trace_id, expect):
    """Every span of one trace, as (service, span) pairs, once `expect` holds or the wait is over."""
    found = []
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        reply = httpx.get(f"{jaeger}/api/v3/traces/{trace_id}", timeout=5)
        if reply.status_code == 200:
            found = [(next(a["value"]["stringValue"] for a in rs["resource"]["attributes"]
                           if a["key"] == "service.name"), span)
                     for rs in reply.json()["result"]["resourceSpans"]
                     for ss in rs["scopeSpans"] for span in ss["spans"]]
            if expect(found):
                return found
        time.sleep(1)
    return found


def attributes(span):
    return {a["key"]: next(iter(a["value"].values())) for a in span.get("attributes", [])}


def server_span(found, tool):
    return next((s for svc, s in found if svc == "ledgergate" and s["name"] == f"tools/call {tool}"), None)


def query(prometheus, promql, expect):
    """A Prometheus instant query's result, once `expect` holds or the wait is over."""
    result = []
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        result = httpx.get(f"{prometheus}/api/v1/query", params={"query": promql}, timeout=5).json()["data"]["result"]
        if expect(result):
            return result
        time.sleep(1)
    return result


def test_a_tool_call_is_one_server_span_whose_parent_is_the_callers(http, jaeger) -> None:
    reply, trace_id, parent_id = traced_call(http, "list_accounts", {"customer_id": "C-1004"})
    assert reply.status_code == 200
    span = server_span(spans_of(jaeger, trace_id, lambda f: server_span(f, "list_accounts")), "list_accounts")
    assert span is not None, f"no span 'tools/call list_accounts' in trace {trace_id}"
    assert span["kind"] in (2, "SPAN_KIND_SERVER")
    assert span["parentSpanId"] == parent_id
    found = attributes(span)
    assert found["mcp.method.name"] == "tools/call"
    assert found["gen_ai.tool.name"] == "list_accounts"
    assert found["gen_ai.operation.name"] == "execute_tool"
    assert found["ledgergate.client.id"] == "ledgergate-lab"
    assert "error.type" not in found


def test_a_tool_error_is_a_failure_on_the_span_and_in_the_metric_though_http_says_200(http, jaeger, prometheus) -> None:
    reply, trace_id, _ = traced_call(http, "get_account", {"account_id": "A-9999"})
    assert reply.status_code == 200 and reply.json()["result"]["isError"] is True
    span = server_span(spans_of(jaeger, trace_id, lambda f: server_span(f, "get_account")), "get_account")
    assert span is not None and attributes(span).get("error.type") == "tool_error"
    series = 'mcp_server_operation_duration_seconds_count{gen_ai_tool_name="get_account",error_type="tool_error"}'
    assert query(prometheus, series, bool), "no tool_error series for get_account"


def test_the_cards_call_joins_the_same_trace_through_keycloak_and_the_cards_api(http, jaeger) -> None:
    reply, trace_id, _ = traced_call(http, "list_cards", {})
    assert reply.status_code == 200 and not reply.json()["result"].get("isError")

    def complete(found):
        return {"ledgergate", "keycloak", "cards-api"} <= {svc for svc, _ in found}

    found = spans_of(jaeger, trace_id, complete)
    assert complete(found), f"services in trace {trace_id}: {sorted({svc for svc, _ in found})}"
    by_id = {s["spanId"]: (svc, s) for svc, s in found}
    cards = next(s for svc, s in found if svc == "cards-api")
    caller = by_id[cards["parentSpanId"]]          # the LedgerGate span that called the Cards API
    assert caller[0] == "ledgergate" and by_id[caller[1]["parentSpanId"]][1]["name"] == "tools/call list_cards"


def test_the_duration_metric_has_the_tool_and_the_client_as_labels(http, prometheus) -> None:
    rpc(http, "tools/call", {"name": "list_accounts", "arguments": {"customer_id": "C-1004"}}, name="list_accounts")
    series = ('mcp_server_operation_duration_seconds_count{mcp_method_name="tools/call",'
              'gen_ai_tool_name="list_accounts",ledgergate_client_id="ledgergate-lab"}')
    assert query(prometheus, series, bool)


def test_no_metric_label_names_a_customer_or_an_account(prometheus) -> None:
    reply = httpx.get(f"{prometheus}/api/v1/series", params={"match[]": '{job="ledgergate"}'}, timeout=5).json()
    values = {value for series in reply["data"] for value in series.values()}
    assert values and not [v for v in values if re.search(r"\b[CA]-\d{4}\b", v)]


def test_a_refused_token_is_counted_by_its_reason(http, prometheus) -> None:
    before = query(prometheus, 'sum(ledgergate_auth_refusals_total{reason="malformed"})', lambda r: True)
    count = float(before[0]["value"][1]) if before else 0.0
    refused = httpx.post(f"{str(http.base_url).rstrip('/')}/mcp", json={}, timeout=5,
                         headers={"Authorization": "Bearer not-a-token", "Content-Type": "application/json"})
    assert refused.status_code == 401
    after = query(prometheus, 'sum(ledgergate_auth_refusals_total{reason="malformed"})',
                  lambda r: bool(r) and float(r[0]["value"][1]) > count)
    assert after and float(after[0]["value"][1]) > count


def test_the_two_alert_rules_are_loaded_and_leave_out_the_callers_mistakes(prometheus) -> None:
    groups = httpx.get(f"{prometheus}/api/v1/rules", timeout=5).json()["data"]["groups"]
    rules = {r["name"]: r for g in groups for r in g["rules"]}
    assert {"ToolErrorRatioHigh", "ToolLatencyHigh"} <= set(rules)
    assert CALLER_FAULTS in rules["ToolErrorRatioHigh"]["query"]
    assert all(rules[n]["annotations"].get("runbook_url") for n in ("ToolErrorRatioHigh", "ToolLatencyHigh"))


def test_the_resource_carries_the_release(prometheus) -> None:
    result = query(prometheus, 'target_info{job="ledgergate"}', bool)
    assert result and all(r["metric"].get("service_version") for r in result)
