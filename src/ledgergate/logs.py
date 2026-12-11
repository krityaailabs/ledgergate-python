"""Section 12.8: log lines a machine can read, each carrying the trace it belongs to.

Protocol logging (notifications/message to the client) is deprecated in MCP 2026-07-28; LedgerGate never sends
it. Its logs go to standard output, one JSON object per line, with trace_id and span_id when a span is active, so
a log line leads to its trace and a trace to its log lines. Switched on with LEDGERGATE_LOG_FORMAT=json.

A log line never holds a token, a secret or a tool's arguments. The code logs reasons, not values.
"""

import json
import logging
import os
import sys
from datetime import UTC, datetime

from opentelemetry import trace

EXTRA_FIELDS = ("refusal_reason",)      # fields some log calls add with extra={...}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line = {
            "time": datetime.fromtimestamp(record.created, UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        span = trace.get_current_span().get_span_context()
        if span.is_valid:
            line["trace_id"] = format(span.trace_id, "032x")
            line["span_id"] = format(span.span_id, "016x")
        for field in EXTRA_FIELDS:
            if hasattr(record, field):
                line[field] = getattr(record, field)
        if record.exc_info:
            line["exception"] = record.exc_info[0].__name__ if record.exc_info[0] else ""
        return json.dumps(line, ensure_ascii=False)


def setup() -> bool:
    """JSON lines on standard output for LedgerGate's own loggers and uvicorn's. True when switched on."""
    if os.environ.get("LEDGERGATE_LOG_FORMAT", "").lower() != "json":
        return False
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.INFO)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers = []
        logger.propagate = True
    return True
