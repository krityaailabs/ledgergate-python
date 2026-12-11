"""Lab s13: the incident drill's own program. You start it through labs/s13/drill.sh, not by hand.

    drill.py traffic        two clients call LedgerGate until stopped: Dara through the bank's assistant
                            (ledgergate-lab: list_accounts and list_cards, each once a second) and the bank's
                            reconciliation job (bank-reconciler: get_branch_hours every two seconds)
    drill.py pick SEED      which fault a seed injects (drill.sh uses it; reading it spoils the drill)
    drill.py inject FAULT   the two faults made at the authorization server, through Keycloak's admin API
    drill.py revert         undo both, whether or not they were made
    drill.py check          compare labs/s13/incident.json with the drill that ran

Runs in the `drill` container (compose.observability.yaml), on the host's network, so it signs in at the same
addresses your browser uses. Standard library only. Test users, passwords and secrets exist only in the lab realm.
"""

import base64
import datetime
import hashlib
import html
import json
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

LAB = Path(__file__).resolve().parent
STATE = LAB / ".drill" / "state.json"
INCIDENT = LAB / "incident.json"
SERVER = f"http://localhost:{os.environ.get('LEDGERGATE_PORT', '8080')}"
KEYCLOAK = f"http://localhost:{os.environ.get('KEYCLOAK_PORT', '8180')}"
REALM = "ledgergate"
REDIRECT_URI = "http://127.0.0.1:8976/callback"      # registered for the lab client; nothing listens there
TOKEN_EVERY = 60                                      # seconds; tokens last five minutes

# The causes an incident record may name. Only four of them are ever injected.
CAUSES = ("downstream-latency", "downstream-errors", "token-audience-config", "client-scope-removed",
          "signing-key-rotation", "breaking-tool-change", "noisy-client")
FAULTS = ("latency", "errors", "audience", "scope")
# What a correct record says for each fault: the alert, the cause, the tool and the clients.
ANSWERS = {
    "latency": ("ToolLatencyHigh", "downstream-latency", "list_cards", ["ledgergate-lab"]),
    "errors": ("ToolErrorRatioHigh", "downstream-errors", "list_cards", ["ledgergate-lab"]),
    "audience": ("TokenRefusalsHigh", "token-audience-config", "all", "all"),
    "scope": ("TokenRefusalsHigh", "client-scope-removed", "get_branch_hours", ["bank-reconciler"]),
}
ALL_CLIENTS = ["bank-reconciler", "ledgergate-lab"]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None                                   # we read the redirect ourselves


OPENER = urllib.request.build_opener(NoRedirect)


def http(url, data=None, headers=None, method=None, form=True):
    """Status, headers and body text, also for 3xx and 4xx answers."""
    if data is not None:
        data = urlencode(data).encode() if form else json.dumps(data).encode()
    request = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with OPENER.open(request, timeout=15) as reply:
            return reply.status, reply.headers, reply.read().decode()
    except urllib.error.HTTPError as reply:
        return reply.code, reply.headers, reply.read().decode()


# --- Signing in -------------------------------------------------------------------------------------------------

def dara_token() -> str:
    """The authorization code flow with PKCE for Dara, as labs/s04 does it, playing the browser too."""
    _, _, body = http(f"{SERVER}/.well-known/oauth-protected-resource/mcp")
    resource = json.loads(body)
    issuer = resource["authorization_servers"][0]
    _, _, body = http(f"{issuer}/.well-known/openid-configuration")
    server = json.loads(body)
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    query = {"response_type": "code", "client_id": "ledgergate-lab", "redirect_uri": REDIRECT_URI,
             "scope": " ".join(resource.get("scopes_supported", [])), "state": state,
             "code_challenge": challenge, "code_challenge_method": "S256", "resource": resource["resource"]}
    _, headers, page = http(server["authorization_endpoint"] + "?" + urlencode(query))
    form = re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', page)
    if form is None:
        raise RuntimeError("no login page from Keycloak")
    cookies = "; ".join(c.split(";", 1)[0] for c in headers.get_all("Set-Cookie") or [])
    status, headers, _ = http(html.unescape(form.group(1)), {"username": "dara", "password": "dara-local-only"},
                              {"Cookie": cookies})
    callback = parse_qs(urlsplit(headers.get("Location", "")).query)
    if status != 302 or callback.get("state") != [state]:
        raise RuntimeError(f"sign-in failed (HTTP {status})")
    status, _, body = http(server["token_endpoint"], {
        "grant_type": "authorization_code", "code": callback["code"][0], "redirect_uri": REDIRECT_URI,
        "client_id": "ledgergate-lab", "code_verifier": verifier, "resource": resource["resource"]})
    if status != 200:
        raise RuntimeError(f"token request failed (HTTP {status})")
    return json.loads(body)["access_token"]


def reconciler_token() -> str:
    """The bank's reconciliation job: the client credentials grant with its client secret (labs/s07)."""
    status, _, body = http(f"{KEYCLOAK}/realms/{REALM}/protocol/openid-connect/token", {
        "grant_type": "client_credentials", "client_id": "bank-reconciler",
        "client_secret": os.environ["BANK_RECONCILER_SECRET"], "resource": f"{SERVER}/mcp"})
    if status != 200:
        raise RuntimeError(f"token request failed (HTTP {status})")
    return json.loads(body)["access_token"]


# --- Traffic ----------------------------------------------------------------------------------------------------

def call(token: str, tool: str, arguments: dict) -> int:
    """One tool call that starts a trace of its own; returns the HTTP status."""
    meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
            "io.modelcontextprotocol/clientInfo": {"name": "lab-s13-drill", "version": "1.0.0"},
            "io.modelcontextprotocol/clientCapabilities": {},
            "traceparent": f"00-{secrets.token_hex(16)}-{secrets.token_hex(8)}-01"}
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": tool, "arguments": arguments, "_meta": meta}}
    status, _, _ = http(f"{SERVER}/mcp", body, form=False, headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2026-07-28",
        "Mcp-Method": "tools/call", "Mcp-Name": tool})
    return status


def traffic() -> None:
    tokens, fetched, tick_count, calls = {}, 0.0, 0, 0
    started = time.monotonic()
    while True:
        tick = time.monotonic()
        if tick - fetched >= TOKEN_EVERY:            # fresh tokens every minute, so a change at the
            for name, fetch in (("dara", dara_token), ("reconciler", reconciler_token)):   # server shows soon
                try:
                    tokens[name] = fetch()
                except (RuntimeError, OSError, KeyError, ValueError) as failed:
                    print(f"could not sign in {name}: {failed}", flush=True)
            fetched = tick
        try:
            if "dara" in tokens:
                call(tokens["dara"], "list_accounts", {"customer_id": "C-1004"})
                call(tokens["dara"], "list_cards", {})
                calls += 2
            if "reconciler" in tokens and tick_count % 2 == 0:
                call(tokens["reconciler"], "get_branch_hours", {"branch": "LG-001"})
                calls += 1
        except OSError as failed:
            print(f"LedgerGate did not answer: {failed}", flush=True)
        tick_count += 1
        if tick_count % 60 == 0:
            print(f"{int(time.monotonic() - started)} s: {calls} calls sent", flush=True)
        time.sleep(max(0.0, 1.0 - (time.monotonic() - tick)))


# --- Faults at the authorization server ---------------------------------------------------------------------------

def admin(path: str, method: str = "GET", data=None):
    status, _, body = http(f"{KEYCLOAK}/realms/master/protocol/openid-connect/token", {
        "grant_type": "password", "client_id": "admin-cli",
        "username": os.environ["KEYCLOAK_ADMIN_USER"], "password": os.environ["KEYCLOAK_ADMIN_PASSWORD"]})
    if status != 200:
        sys.exit(f"Keycloak admin sign-in failed (HTTP {status})")
    token = json.loads(body)["access_token"]
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    status, _, body = http(f"{KEYCLOAK}/admin/realms/{REALM}{path}", data, headers, method, form=False)
    if status >= 300:
        sys.exit(f"Keycloak admin {method} {path} failed (HTTP {status})")
    return json.loads(body) if body else None


def audience_mapper():
    scope = next(s for s in admin("/client-scopes") if s["name"] == "ledgergate")
    mapper = next(m for m in scope["protocolMappers"] if m["protocolMapper"] == "oidc-audience-mapper")
    return scope["id"], mapper


def set_audience(slash: bool) -> None:
    """The fault: someone tidies the audience value with a trailing slash. Every new token is for another address."""
    scope_id, mapper = audience_mapper()
    value = mapper["config"]["included.custom.audience"].rstrip("/")
    mapper["config"]["included.custom.audience"] = value + ("/" if slash else "")
    admin(f"/client-scopes/{scope_id}/protocol-mappers/models/{mapper['id']}", "PUT", mapper)


def set_reconciler_scope(present: bool) -> None:
    """The fault: someone removes the scope that names LedgerGate from the reconciliation job's default scopes."""
    client = admin("/clients?clientId=bank-reconciler")[0]
    scope = next(s for s in admin("/client-scopes") if s["name"] == "ledgergate")
    admin(f"/clients/{client['id']}/default-client-scopes/{scope['id']}", "PUT" if present else "DELETE")


def pick(seed: str) -> str:
    return FAULTS[int(hashlib.sha256(f"lab-s13:{seed}".encode()).hexdigest(), 16) % len(FAULTS)]


# --- The check ----------------------------------------------------------------------------------------------------

def minutes(value: str) -> int:
    hours, mins = value.split(":")
    return int(hours) * 60 + int(mins)


def check() -> int:
    if not STATE.exists():
        print("No drill has run: start one with labs/s13/drill.sh start")
        return 2
    if not INCIDENT.exists():
        print("No incident record: copy labs/s13/incident.example.json to labs/s13/incident.json and fill it in")
        return 2
    state = json.loads(STATE.read_text(encoding="utf-8"))
    record = json.loads(INCIDENT.read_text(encoding="utf-8"))
    alert, cause, tool, clients = ANSWERS[pick(state["seed"])]
    wrong = []
    if record.get("alert") != alert:
        wrong.append("alert")
    if record.get("cause") not in CAUSES:
        wrong.append("cause (not one of: " + ", ".join(CAUSES) + ")")
    elif record.get("cause") != cause:
        wrong.append("cause")
    if record.get("tool") != tool:
        wrong.append("tool")
    given = record.get("clients")
    if isinstance(given, str) and given != "all":
        given = [given]                              # one client written without the brackets
    given = "all" if given == "all" or sorted(given or []) == ALL_CLIENTS else sorted(given or [])
    if given != clients:
        wrong.append("clients")
    # The minute the fault began, in UTC or in your own time zone; two minutes either way.
    injected = datetime.datetime.fromisoformat(state["injected_at"])
    offset = os.environ.get("DRILL_TZ_OFFSET", "+0000")
    shift = (1 if offset[0] == "+" else -1) * (int(offset[1:3]) * 60 + int(offset[3:5]))
    began = injected.hour * 60 + injected.minute
    try:
        said = minutes(str(record.get("started", "")))
        if min(abs((said - began + 720) % 1440 - 720), abs((said - began - shift + 720) % 1440 - 720)) > 2:
            wrong.append("started")
    except ValueError:
        wrong.append("started (HH:MM)")
    if not str(record.get("evidence", "")).strip():
        wrong.append("evidence (say what you looked at)")
    if wrong:
        print("FAIL (check these fields): " + ", ".join(wrong))
        return 1
    print(f"PASS (seed {state['seed']}): every field of the incident record matches the drill")
    return 0


def main() -> int:
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "traffic":
        traffic()
    elif command == "pick" and len(sys.argv) == 3:
        print(pick(sys.argv[2]))
    elif command == "inject" and len(sys.argv) == 3 and sys.argv[2] in ("audience", "scope"):
        set_audience(True) if sys.argv[2] == "audience" else set_reconciler_scope(False)
    elif command == "revert":
        set_audience(False)
        set_reconciler_scope(True)
    elif command == "check":
        return check()
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
