"""Section 12: spans, metrics, audit records and log lines, checked in-process with in-memory exporters.

The OpenTelemetry providers are global and can be set once per process, so this module sets them once (if no
other test did) and reads what each request left behind.
"""

import json
import logging

import pytest
from opentelemetry import metrics, trace
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind
from tokens import mint

from ledgergate import audit, logs, telemetry

SPANS = InMemorySpanExporter()
READER = InMemoryMetricReader()
TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"
PARENT_ID = "00f067aa0ba902b7"
BASE = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "tools/call"}
META = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
        "io.modelcontextprotocol/clientCapabilities": {},
        "traceparent": f"00-{TRACE_ID}-{PARENT_ID}-01"}


@pytest.fixture(scope="module", autouse=True)
def _providers():
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(SPANS))
    trace.set_tracer_provider(provider)
    metrics.set_meter_provider(MeterProvider(metric_readers=[READER]))


def call(http, tool, arguments, token=None, meta=META):
    SPANS.clear()
    headers = BASE | {"Mcp-Name": tool, "Authorization": f"Bearer {token or mint()}"}
    body = {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
            "params": {"name": tool, "arguments": arguments, "_meta": meta}}
    return http.post("/mcp", headers=headers, json=body)


def server_span(tool):
    return next(s for s in SPANS.get_finished_spans() if s.name == f"tools/call {tool}")


def duration_points():
    data = READER.get_metrics_data()
    return [point for rm in data.resource_metrics for sm in rm.scope_metrics for m in sm.metrics
            if m.name == "mcp.server.operation.duration" for point in m.data.data_points]


def test_a_tool_call_has_one_server_span_named_after_method_and_tool(lab_http) -> None:
    assert call(lab_http, "list_accounts", {"customer_id": "C-1004"}).status_code == 200
    span = server_span("list_accounts")
    assert span.kind == SpanKind.SERVER
    assert span.attributes["mcp.method.name"] == "tools/call"
    assert span.attributes["gen_ai.tool.name"] == "list_accounts"
    assert span.attributes["gen_ai.operation.name"] == "execute_tool"
    assert span.attributes["ledgergate.client.id"] == "ledgergate-lab"
    assert "error.type" not in span.attributes


def test_the_parent_comes_from_the_requests_meta(lab_http) -> None:
    call(lab_http, "list_accounts", {"customer_id": "C-1004"})
    span = server_span("list_accounts")
    assert format(span.context.trace_id, "032x") == TRACE_ID
    assert format(span.parent.span_id, "016x") == PARENT_ID


def test_a_tool_error_is_an_error_on_the_span_although_http_says_200(lab_http) -> None:
    reply = call(lab_http, "get_account", {"account_id": "A-9999"})
    assert reply.status_code == 200 and reply.json()["result"]["isError"] is True
    assert server_span("get_account").attributes["error.type"] == "tool_error"


def test_the_duration_metric_has_method_tool_and_client_labels(lab_http) -> None:
    # The "tool_error" label is the lab's (tests/test_labs.py, s12).
    call(lab_http, "list_accounts", {"customer_id": "C-1004"})
    labels = [dict(p.attributes) for p in duration_points()]
    assert {"mcp.method.name": "tools/call", "gen_ai.tool.name": "list_accounts",
            "ledgergate.client.id": "ledgergate-lab"} in labels


def test_the_span_keeps_the_exact_client(lab_http) -> None:
    # On the metric an unknown client becomes "other": the lab's (tests/test_labs.py, s12).
    client = "http://client-site/budget-helper.json"
    call(lab_http, "list_accounts", {"customer_id": "C-1004"}, token=mint(azp=client))
    assert server_span("list_accounts").attributes["ledgergate.client.id"] == client


def test_no_metric_label_holds_a_customer_or_account(lab_http) -> None:
    call(lab_http, "list_accounts", {"customer_id": "C-1004"})
    values = " ".join(str(v) for p in duration_points() for v in p.attributes.values())
    assert "C-1004" not in values and "A-20" not in values


def test_the_outbound_calls_carry_the_trace(monkeypatch) -> None:
    from ledgergate import cards_client

    sent = []

    class Reply:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b'{"access_token": "x", "cards": []}'

    def fake_urlopen(request, timeout):
        sent.append(dict(request.header_items()))
        return Reply()

    monkeypatch.setattr(cards_client, "urlopen", fake_urlopen)
    SPANS.clear()
    with trace.get_tracer("test").start_as_current_span("tools/call list_cards") as parent:
        cards_client.fetch_cards("user-token")
    trace_id = format(parent.get_span_context().trace_id, "032x")
    assert all(h.get("Traceparent", "").startswith(f"00-{trace_id}-") for h in sent) and len(sent) == 2
    names = [s.name for s in SPANS.get_finished_spans() if s.kind == SpanKind.CLIENT]
    assert names == ["POST /realms/ledgergate/protocol/openid-connect/token", "GET /cards"]


def test_a_refused_token_is_counted_by_reason(lab_http) -> None:
    call(lab_http, "list_accounts", {"customer_id": "C-1004"}, token=mint(aud="http://localhost:8090/mcp"))
    data = READER.get_metrics_data()
    points = [dict(p.attributes) for rm in data.resource_metrics for sm in rm.scope_metrics for m in sm.metrics
              if m.name == "ledgergate.auth.refusals" for p in m.data.data_points]
    assert {"reason": "audience", "http.response.status_code": 401} in points


def test_a_token_with_no_audience_at_all_is_counted_as_audience(lab_http) -> None:
    # Section 13: a client scope removed at Keycloak gives a token with no aud claim. Java names it audience too.
    call(lab_http, "list_accounts", {"customer_id": "C-1004"}, token=mint(aud=None))
    data = READER.get_metrics_data()
    points = [dict(p.attributes) for rm in data.resource_metrics for sm in rm.scope_metrics for m in sm.metrics
              if m.name == "ledgergate.auth.refusals" for p in m.data.data_points]
    assert {"reason": "audience", "http.response.status_code": 401} in points
    assert {"reason": "malformed", "http.response.status_code": 401} not in points


def records():
    file = audit.path()
    return [json.loads(line) for line in file.read_text(encoding="utf-8").splitlines()] if file.exists() else []


def test_a_tool_call_writes_one_audit_record_without_the_token(lab_http) -> None:
    token = mint()
    call(lab_http, "list_accounts", {"customer_id": "C-1004"}, token=token)
    (record,) = records()
    assert record["actor"] and record["client"] == "ledgergate-lab" and record["customer"] == "C-1004"
    assert record["tool"] == "list_accounts" and record["outcome"] == "success"
    assert record["args_digest"] == audit.args_digest({"customer_id": "C-1004"})
    assert record["trace_id"] == TRACE_ID and record["prev"] == audit.GENESIS
    assert token not in audit.path().read_text(encoding="utf-8")


def test_each_record_carries_the_hash_of_the_one_before(lab_http) -> None:
    # That the hash covers the record, and an edit shows, is the lab's (tests/test_labs.py, s12).
    call(lab_http, "list_accounts", {"customer_id": "C-1004"})
    call(lab_http, "get_account", {"account_id": "A-9999"})
    first, second = records()
    assert second["prev"] == first["hash"]


def test_a_refused_token_is_counted_but_not_audited(lab_http) -> None:
    # No verified identity: one audit record per anonymous request would let anyone fill the audit volume.
    assert call(lab_http, "list_accounts", {"customer_id": "C-1004"}, token=mint(exp=1)).status_code == 401
    assert records() == []


def test_a_missing_scope_is_audited_with_the_signed_in_user(lab_http) -> None:
    reply = call(lab_http, "list_accounts", {"customer_id": "C-1004"}, token=mint(scope="ledgergate"))
    assert reply.status_code == 403
    (record,) = records()
    assert record["outcome"] == "refused:scope" and record["tool"] == "list_accounts"
    assert record["customer"] == "C-1004" and record["client"] == "ledgergate-lab"


def test_the_metric_takes_its_client_through_the_label_rule(lab_http, monkeypatch) -> None:
    # Which clients keep their name is the lab's (tests/test_labs.py, s12); that the metric uses the rule is this.
    monkeypatch.setattr(telemetry, "client_label", lambda client: "label-rule")
    call(lab_http, "list_accounts", {"customer_id": "C-1004"}, token=mint(azp="http://client-site/budget-helper.json"))
    assert "label-rule" in {p.attributes["ledgergate.client.id"] for p in duration_points()}


def test_an_unknown_tool_or_method_is_other_on_the_metric_and_in_the_record(lab_http) -> None:
    # Python's protocol layer (ModernOnly) refuses an unknown tool before it reaches a tool; the rule still holds.
    name = "no_such_tool_8f3a"
    call(lab_http, name, {})
    assert name not in {v for p in duration_points() for v in p.attributes.values()}
    assert name not in audit.path().read_text(encoding="utf-8") if audit.path().exists() else True
    assert telemetry.tool_label(name) == "other" and telemetry.tool_label("list_cards") == "list_cards"
    assert telemetry.method_label("tools/call") == "tools/call" and telemetry.method_label("x/y") == "other"


def test_a_damaged_audit_file_stops_payments_but_not_reads(lab_http) -> None:
    file = audit.path()
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(b'{"hash": "torn')            # a last line cut short: it cannot be read
    audit._last.pop(str(file), None)
    reply = call(lab_http, "list_accounts", {"customer_id": "C-1004"})
    assert reply.status_code == 200 and reply.json()["result"]["isError"] is False
    with pytest.raises(audit.AuditUnavailable):
        audit.payment_authorised({"amount": "1.00"})
    audit._last.pop(str(file), None)


def test_no_audit_record_no_payment(lab_http, monkeypatch) -> None:
    from ledgergate.bank.data import ACCOUNTS

    monkeypatch.setattr(audit, "payment_authorised", lambda args: (_ for _ in ()).throw(audit.AuditUnavailable()))
    before = ACCOUNTS["A-2006"]["balance"]
    args = {"customer_id": "C-1004", "from_account_id": "A-2006", "to_account_id": "A-2007", "amount": "1.00",
            "reference": "Audit test", "idempotency_key": "audit-test-0001"}
    meta = META | {"io.modelcontextprotocol/clientCapabilities": {"elicitation": {"form": {}}}}
    first = call(lab_http, "make_payment", args, meta=meta).json()["result"]
    headers = BASE | {"Mcp-Name": "make_payment", "Authorization": f"Bearer {mint()}"}
    retry = {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {
        "name": "make_payment", "arguments": args, "_meta": meta, "requestState": first["requestState"],
        "inputResponses": {"confirm": {"action": "accept", "content": {"confirm": True}}}}}
    result = lab_http.post("/mcp", headers=headers, json=retry).json()["result"]
    assert result["isError"] is True and "could not be recorded" in result["content"][0]["text"]
    assert ACCOUNTS["A-2006"]["balance"] == before
    outcomes = [r["outcome"] for r in records()]
    assert len(outcomes) == 2 and outcomes[0] == "input_required"


def test_a_log_line_is_json_with_the_trace_it_belongs_to() -> None:
    record = logging.LogRecord("ledgergate.auth", logging.INFO, __file__, 1, "Refused an access token", None, None)
    record.refusal_reason = "audience"
    with trace.get_tracer("test").start_as_current_span("tools/call list_cards") as span:
        line = json.loads(logs.JsonFormatter().format(record))
    assert line["trace_id"] == format(span.get_span_context().trace_id, "032x")
    assert line["span_id"] == format(span.get_span_context().span_id, "016x")
    assert line["refusal_reason"] == "audience" and line["level"] == "INFO"


def test_setup_does_nothing_without_an_endpoint(monkeypatch) -> None:
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    assert telemetry.setup("0.1.0") is False


# Final pass (S12-#5, #15): a refusal from Cards is a status on the span, the same on both tracks, and no
# exception message is put on the span.
def test_an_http_error_from_cards_is_its_status_on_the_span(monkeypatch) -> None:
    import io
    import urllib.error

    from ledgergate import cards_client

    def fake_urlopen(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 503, "Service Unavailable with a secret", {}, io.BytesIO())

    monkeypatch.setattr(cards_client, "urlopen", fake_urlopen)
    SPANS.clear()
    with pytest.raises(cards_client.CardsUnavailable):
        cards_client.fetch_cards("user-token")
    span = next(s for s in SPANS.get_finished_spans() if s.kind == SpanKind.CLIENT)
    assert span.attributes["http.response.status_code"] == 503
    assert span.attributes["error.type"] == "503"
    assert span.events == () and "secret" not in str(span.status.description)


# Final pass (S12-#26): the label rule inside Observe itself, with a context the protocol layer never lets through.
def test_observe_labels_an_unknown_tool_and_method_other(monkeypatch) -> None:
    import types

    import anyio

    written = []
    monkeypatch.setattr(audit, "tool_call", lambda tool, arguments, result: written.append(tool))

    async def call_next(ctx):
        return {"content": [], "isError": False}

    for method, params in (("tools/call", {"name": "no_such_tool_5d1e", "arguments": {}}), ("x/unknown", {})):
        anyio.run(telemetry.Observe(), types.SimpleNamespace(method=method, params=params), call_next)
    labels = [p.attributes for p in duration_points()]
    assert {"mcp.method.name": "tools/call", "gen_ai.tool.name": "other"}.items() <= next(
        a for a in labels if a.get("gen_ai.tool.name") == "other").items()
    assert any(a.get("mcp.method.name") == "other" for a in labels)
    assert written == ["other"]


# Final pass (S12-#17): the canonical JSON of values that are not strings, the same bytes as the Java track's test.
def test_canonical_json_of_numbers_lists_and_non_ascii() -> None:
    value = {"b": 5, "a": [True, None, 1.5], "c": "\u00e9\n", "account_id": "A-2006", "limit": 5}
    assert audit.canonical(value) == '{"a":[true,null,1.5],"account_id":"A-2006","b":5,"c":"\u00e9\\n","limit":5}'.encode()
    assert audit.args_digest(value) == "921657f40939b0a4d9931a19f1236a1c7332d2846b9b874257810ea6a1588159"
