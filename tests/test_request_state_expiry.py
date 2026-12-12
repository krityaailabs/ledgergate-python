"""Final pass (S03-B1): a confirmation's state expires. The server reads the window when it starts, so this runs
a second server process with a one-second window: an answer sent at once is accepted, one sent after the window is
refused. The Java track has the same test (RequestStateExpiryTest)."""

import json
import os
import pathlib
import subprocess
import sys

CHILD = """
import json, os, sys, time
sys.path.insert(0, "tests")
import tokens
os.environ.update(LEDGERGATE_AUTH_ISSUER=tokens.ISSUER, LEDGERGATE_RESOURCE_URL=tokens.RESOURCE,
                  LEDGERGATE_JWKS_URL=tokens.publish_keys(), LEDGERGATE_REQUEST_STATE_TTL_SECONDS="1")
from starlette.testclient import TestClient
from test_auth import PAY, pay
from ledgergate.server import app

ACCEPT = {"confirm": {"action": "accept", "content": {"confirm": True}}}
out = {}
with TestClient(app, base_url="http://localhost:8080") as http:
    for name, key, wait in (("in_time", "expiry-test-0001", 0), ("late", "expiry-test-0002", 2.5)):
        extra = {"arguments": PAY["arguments"] | {"idempotency_key": key}}
        state = pay(http, tokens.mint(), extra)["result"]["requestState"]
        time.sleep(wait)
        out[name] = pay(http, tokens.mint(), extra | {"inputResponses": ACCEPT, "requestState": state})
print(json.dumps(out))
"""


def test_a_confirmation_expires(tmp_path) -> None:
    root = pathlib.Path(__file__).resolve().parent.parent
    env = os.environ | {"LEDGERGATE_AUDIT_FILE": str(tmp_path / "audit.jsonl")}
    env.pop("LEDGERGATE_REQUEST_STATE_TTL_SECONDS", None)
    run = subprocess.run([sys.executable, "-c", CHILD], cwd=root, env=env, capture_output=True, text=True,
                         timeout=120, check=False)
    assert run.returncode == 0, run.stderr[-2000:]
    out = json.loads(run.stdout.strip().splitlines()[-1])
    assert out["in_time"]["result"]["structuredContent"]["status"] == "completed"
    late = out["late"]["error"]
    assert (late["code"], late["message"]) == (-32602, "Invalid or expired requestState")
