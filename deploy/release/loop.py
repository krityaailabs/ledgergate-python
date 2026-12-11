"""Section 10.8: send MCP requests without a pause while a release rolls out, and count what came back.

Every request is a tools/list without a token, so the answer LedgerGate gives is the 401 challenge. Any other
outcome (a refused connection, a reset, a 502 from the proxy) is a call a client would have lost.

usage: python deploy/release/loop.py [seconds] [address]     (default: 20 seconds, https://localhost:8443/mcp)
Through TLS, point Python at Caddy's root certificate: SSL_CERT_FILE=.secrets/caddy-root.crt
"""

import collections
import json
import socket
import sys
import time
import urllib.error
import urllib.request

SECONDS = float(sys.argv[1]) if len(sys.argv) > 1 else 20.0
URL = sys.argv[2] if len(sys.argv) > 2 else "https://localhost:8443/mcp"
BODY = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {
    "_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28"}}}).encode()
HEADERS = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
           "MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "tools/list"}

# "localhost" can mean ::1 or 127.0.0.1; the demo stack listens on 127.0.0.1 only, so try that first
# (otherwise every new connection on Windows waits for ::1 to be refused).
_getaddrinfo = socket.getaddrinfo
socket.getaddrinfo = lambda *args, **kwargs: sorted(_getaddrinfo(*args, **kwargs),
                                                     key=lambda found: found[0] != socket.AF_INET)

outcomes = collections.Counter()
end = time.monotonic() + SECONDS
while time.monotonic() < end:
    request = urllib.request.Request(URL, data=BODY, headers=HEADERS, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            outcomes[str(response.status)] += 1
    except urllib.error.HTTPError as error:
        outcomes[str(error.code)] += 1
    except OSError as error:                       # refused, reset, timed out: no HTTP answer at all
        outcomes[type(error).__name__] += 1
    time.sleep(0.05)

lost = sum(count for outcome, count in outcomes.items() if outcome != "401")
print(f"requests: {sum(outcomes.values())}   answered by LedgerGate (401): {outcomes['401']}   lost: {lost}")
for outcome, count in sorted(outcomes.items()):
    print(f"  {outcome}: {count}")
