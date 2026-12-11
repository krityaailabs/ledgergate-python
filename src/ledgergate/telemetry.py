"""Section 12: what LedgerGate tells the people who run it. Traces and metrics, sent with OpenTelemetry.

The MCP Python SDK already records one span per MCP request (its OpenTelemetryMiddleware, on by default), named
and filled in as the OpenTelemetry conventions for MCP ask: "tools/call list_cards", kind SERVER, its parent taken
from the request's _meta. Without an SDK and an exporter those spans go nowhere. setup() adds both, and only when
OTEL_EXPORTER_OTLP_ENDPOINT is set (the observability overlay sets it), so tests and earlier labs are unchanged.

Everything leaves the process as OTLP over HTTP, to the OpenTelemetry Collector. Which backend stores it (Jaeger,
Prometheus, anything else) is the Collector's business, not the server's.
"""

import os
import socket
import time
from typing import Any

from mcp.server.context import CallNext, HandlerResult, ServerMiddleware, ServerRequestContext
from mcp.shared.exceptions import MCPError
from mcp_types import INVALID_PARAMS, CallToolResult
from opentelemetry import metrics, trace
from pydantic import ValidationError

SERVICE_NAME = "ledgergate"
# Histogram buckets for durations in seconds: LedgerGate's own, 5 ms to 10 s, finer at the fast end where tool calls
# land (the conventions advise a coarser 10 ms to 300 s). The SDK's own default boundaries (0, 5, 10, 25, ...) suit
# milliseconds and would put every tool call in the first bucket.
DURATION_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.075, 0.1, 0.25, 0.5, 0.75, 1.0, 2.5, 5.0, 7.5, 10.0)
# The clients set up in the bank's realm in advance. A metric label takes one of these names, or "other".
KNOWN_CLIENTS = frozenset({"ledgergate-lab", "ledgergate-short-lived", "tidewater-ledger-sync", "bank-reconciler"})
OTHER_CLIENT = "other"
# The MCP methods a label may name. A method or tool name comes from the request body, so anything else is "other":
# otherwise any signed-in client could make a new series per request.
MCP_METHODS = frozenset({
    "server/discover", "tools/list", "tools/call", "resources/list", "resources/templates/list", "resources/read",
    "prompts/list", "prompts/get", "completion/complete", "subscriptions/listen"})
OTHER = "other"
_tools: frozenset[str] = frozenset()


def set_tools(names: list[str]) -> None:
    """The tools this server registered (server.py calls it once): the only tool names a label or record keeps."""
    global _tools
    _tools = frozenset(names)


def tool_label(name: str) -> str:
    return name if name in _tools else OTHER


def method_label(method: str) -> str:
    return method if method in MCP_METHODS else OTHER


def setup(version: str) -> bool:
    """Install the OpenTelemetry SDK with OTLP exporters, if an endpoint is configured. True when installed."""
    if not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT") or os.environ.get("OTEL_SDK_DISABLED") == "true":
        return False
    from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    from opentelemetry.sdk.metrics.view import ExplicitBucketHistogramAggregation, View
    from opentelemetry.sdk.resources import OTELResourceDetector, Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    # Who is speaking. service.version marks a release on the dashboard; OTEL_RESOURCE_ATTRIBUTES may override it.
    attributes = {"service.name": SERVICE_NAME, "service.version": version,
                  "service.instance.id": socket.gethostname()}
    resource = Resource(attributes).merge(OTELResourceDetector().detect())
    # The sampler is the SDK's default: parent-based, always on. Every trace is kept, which suits a lab.
    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(tracer_provider)
    # Metrics are sent every OTEL_METRIC_EXPORT_INTERVAL milliseconds (60 s by default; 5 s in the lab).
    duration_view = View(instrument_name="mcp.server.operation.duration",
                         aggregation=ExplicitBucketHistogramAggregation(DURATION_BUCKETS))
    metrics.set_meter_provider(MeterProvider(
        resource=resource, metric_readers=[PeriodicExportingMetricReader(OTLPMetricExporter())],
        views=[duration_view]))
    return True


def error_type(result: HandlerResult = None, error: BaseException | None = None) -> str | None:
    """The convention's error.type for one MCP request: None when it succeeded.

    A JSON-RPC error is its code as text ("-32602"). Anything else that went wrong is the exception's name.
    A tool result with isError: true travels inside a successful HTTP response; the convention names it
    "tool_error", and it is the failure the HTTP status cannot show (lecture 12.1).
    """
    if isinstance(error, MCPError):
        return str(error.error.code)
    if isinstance(error, ValidationError):     # the SDK answers it with invalid params
        return str(INVALID_PARAMS)
    if error is not None:
        return type(error).__qualname__
    # TODO(lab s12): a tool result with isError true (a CallToolResult, or a dict with "isError": True)
    # is the error type "tool_error".
    match result:
        case CallToolResult(is_error=True) | {"isError": True}:
            return "tool_error"
    return None


def client_label(client: str | None) -> str:
    """The client, as a metric label. Only the clients the bank set up in advance keep their name.

    A metric label must come from a small, fixed set of values: every new value makes a new time series. Client
    ID Metadata Documents and dynamic registration let anyone mint a new client ID, so those all become "other".
    Spans and the audit log keep the exact client.
    """
    # TODO(lab s12): only a client in KNOWN_CLIENTS keeps its name; any other client, or none, is OTHER_CLIENT.
    return client if client in KNOWN_CLIENTS else OTHER_CLIENT


_meter = metrics.get_meter("ledgergate")
# The one metric the conventions name for a server. Labels: method, tool, error type, and the client.
DURATION = _meter.create_histogram(
    "mcp.server.operation.duration", unit="s",
    description="MCP request duration as observed on the server, from receipt until the result is sent")
# Every request refused before it reaches a tool, by reason. Never a customer, token or request id as a label.
REFUSALS = _meter.create_counter(
    "ledgergate.auth.refusals", unit="{request}",
    description="Requests refused for a missing, invalid or under-scoped access token, by reason")


AUDIT_FAILURES = _meter.create_counter(
    "ledgergate.audit.write_failures", unit="{record}",
    description="Audit records that could not be written (a payment is refused instead)")


def count_refusal(reason: str, status: int) -> None:
    REFUSALS.add(1, {"reason": reason, "http.response.status_code": status})


class Observe(ServerMiddleware[Any]):
    """Runs inside the SDK's span for every MCP request: adds the client to that span, records the duration
    metric, and writes the audit record of every tool call (ledgergate/audit.py)."""

    async def __call__(self, ctx: ServerRequestContext[Any, Any], call_next: CallNext) -> HandlerResult:
        from ledgergate import audit, auth

        client = auth.signed_in_client()
        if client:
            trace.get_current_span().set_attribute("ledgergate.client.id", client)
        name = ctx.params.get("name") if ctx.params else None
        tool = name if ctx.method == "tools/call" and isinstance(name, str) else None
        started = time.perf_counter()
        result: HandlerResult = None
        error: BaseException | None = None
        try:
            result = await call_next(ctx)
            return result
        except BaseException as raised:
            error = raised
            raise
        finally:
            kind = error_type(result, error)
            labels = {"mcp.method.name": method_label(ctx.method), "ledgergate.client.id": client_label(client)}
            if tool:
                labels["gen_ai.tool.name"] = tool_label(tool)
            if kind:
                labels["error.type"] = kind
            DURATION.record(time.perf_counter() - started, labels)
            if tool:
                audit.tool_call(tool_label(tool), ctx.params.get("arguments"), audit.outcome(result, kind))
