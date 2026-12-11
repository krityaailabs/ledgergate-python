"""Lab s12: read the backends from the command line, the way the dashboard does. Standard library only.

    docker compose -f compose.yaml -f compose.observability.yaml run --rm look trace <trace id>
    docker compose -f compose.yaml -f compose.observability.yaml run --rm look query '<PromQL>'
    docker compose -f compose.yaml -f compose.observability.yaml run --rm look alerts

trace   one trace from Jaeger, as a tree: service, span kind, span name, and the attributes the section talks about;
        SERVER and CLIENT spans only, unless you add --all
query   a Prometheus query, one line per series: its labels and its value
alerts  the alerts Prometheus is evaluating that are pending or firing
"""

import json
import os
import sys
import urllib.parse
import urllib.request

JAEGER = os.environ.get("JAEGER_URL", "http://jaeger:16686")
PROMETHEUS = os.environ.get("PROMETHEUS_URL", "http://prometheus:9090")
KINDS = {1: "INTERNAL", 2: "SERVER", 3: "CLIENT", 4: "PRODUCER", 5: "CONSUMER"}   # OTLP's span kinds
SHOWN = ("mcp.method.name", "gen_ai.tool.name", "ledgergate.client.id", "error.type", "rpc.response.status_code",
         "http.response.status_code")


def get(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=10) as reply:
        return json.load(reply)


def value(attribute: dict) -> str:
    v = attribute.get("value", {})
    return str(next(iter(v.values()), "")) if v else ""


def trace(trace_id: str, everything: bool = False) -> None:
    spans = []
    for resource in get(f"{JAEGER}/api/v3/traces/{trace_id}")["result"]["resourceSpans"]:
        service = next((value(a) for a in resource["resource"]["attributes"] if a["key"] == "service.name"), "?")
        for scope in resource["scopeSpans"]:
            for span in scope["spans"]:
                spans.append((service, span))
    ids = {span["spanId"] for _, span in spans}
    children: dict[str, list] = {}
    for service, span in sorted(spans, key=lambda s: int(s[1]["startTimeUnixNano"])):
        parent = span.get("parentSpanId", "")
        children.setdefault(parent if parent in ids else "", []).append((service, span))
    hidden = 0 if everything else sum(1 for _, s in spans if KINDS.get(s.get("kind")) == "INTERNAL")
    print(f"trace {trace_id}: {len(spans)} spans" + (f" ({hidden} INTERNAL spans not shown; add --all)" if hidden else ""))

    def show(parent: str, depth: int) -> None:
        for service, span in children.get(parent, []):
            kind = KINDS.get(span.get("kind"), str(span.get("kind", "")))
            if kind == "INTERNAL" and not everything:     # work inside one process: its children move up
                show(span["spanId"], depth)
                continue
            ms = (int(span["endTimeUnixNano"]) - int(span["startTimeUnixNano"])) / 1e6
            attributes = {a["key"]: value(a) for a in span.get("attributes", [])}
            extra = " ".join(f"{k}={attributes[k]}" for k in SHOWN if k in attributes)
            print(f"{'  ' * depth}{service:<10} {kind:<8} {span['name']}  ({ms:.1f} ms)  {extra}".rstrip())
            show(span["spanId"], depth + 1)

    show("", 0)


def query(promql: str) -> None:
    result = get(f"{PROMETHEUS}/api/v1/query?" + urllib.parse.urlencode({"query": promql}))["data"]["result"]
    if not result:
        print("(no series)")
    for series in result:
        labels = ", ".join(f'{k}="{v}"' for k, v in sorted(series["metric"].items()))
        print(f"{{{labels}}}  {series['value'][1]}")


def alerts() -> None:
    found = get(f"{PROMETHEUS}/api/v1/alerts")["data"]["alerts"]
    if not found:
        print("(no alert pending or firing)")
    for alert in found:
        labels = ", ".join(f"{k}={v}" for k, v in sorted(alert["labels"].items()) if k != "alertname")
        print(f"{alert['labels']['alertname']:<20} {alert['state']:<8} {labels}")


if __name__ == "__main__":
    command, *rest = sys.argv[1:] or ["help"]
    if command == "trace" and rest:
        trace(rest[0], "--all" in rest)
    elif command == "query" and rest:
        query(rest[0])
    elif command == "alerts":
        alerts()
    else:
        print(__doc__)
