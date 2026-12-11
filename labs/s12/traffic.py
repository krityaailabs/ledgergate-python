"""Lab s12: steady traffic, so the dashboard has something to show and the alerts something to judge.

    docker compose -f compose.yaml -f compose.observability.yaml run --rm -e TOKEN=<token> traffic

Calls list_cards and list_accounts for the signed-in customer once a second each, for SECONDS (default 150), each
call starting a trace of its own (a traceparent in the request's _meta). Prints one line every 30 seconds and a
summary at the end. Tokens last five minutes: fetch a fresh one before each run. Standard library only.
"""

import json
import os
import secrets
import time
import urllib.error
import urllib.request

URL = os.environ.get("LEDGERGATE_MCP_URL", "http://ledgergate:8080/mcp")
TOKEN = os.environ["TOKEN"]
SECONDS = int(os.environ.get("SECONDS", "150"))
CUSTOMER = os.environ.get("CUSTOMER", "C-1004")      # dara's customer
CALLS = {"list_cards": {}, "list_accounts": {"customer_id": CUSTOMER}}


def call(tool: str, arguments: dict) -> tuple[int, bool, str]:
    """(HTTP status, isError, trace id) for one tool call."""
    trace_id = secrets.token_hex(16)
    meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
            "io.modelcontextprotocol/clientInfo": {"name": "lab-s12-traffic", "version": "1.0.0"},
            "io.modelcontextprotocol/clientCapabilities": {},
            "traceparent": f"00-{trace_id}-{secrets.token_hex(8)}-01"}
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": tool, "arguments": arguments, "_meta": meta}}
    request = urllib.request.Request(URL, data=json.dumps(body).encode(), method="POST", headers={
        "Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2026-07-28",
        "Mcp-Method": "tools/call", "Mcp-Name": tool})
    try:
        with urllib.request.urlopen(request, timeout=15) as reply:
            result = json.load(reply).get("result", {})
            return reply.status, bool(result.get("isError")), trace_id
    except urllib.error.HTTPError as refused:
        return refused.code, False, trace_id


def main() -> None:
    totals = {tool: {"calls": 0, "tool_errors": 0, "not_200": 0} for tool in CALLS}
    last_trace = {}
    started = time.monotonic()
    next_report = 30
    while time.monotonic() - started < SECONDS:
        tick = time.monotonic()
        for tool, arguments in CALLS.items():
            status, is_error, trace_id = call(tool, arguments)
            totals[tool]["calls"] += 1
            totals[tool]["tool_errors"] += is_error
            totals[tool]["not_200"] += status != 200
            last_trace[tool] = trace_id
        if time.monotonic() - started >= next_report:
            print(f"{next_report} s: " + ", ".join(f"{t} {v['calls']} calls" for t, v in totals.items()), flush=True)
            next_report += 30
        time.sleep(max(0.0, 1.0 - (time.monotonic() - tick)))
    for tool, counts in totals.items():
        print(f"{tool}: {counts['calls']} calls, {counts['tool_errors']} tool errors, "
              f"{counts['not_200']} not HTTP 200, last trace {last_trace.get(tool, '-')}")


if __name__ == "__main__":
    main()
