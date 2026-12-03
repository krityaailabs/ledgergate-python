"""LedgerGate preview server used in Sections 0 and 1.

Two tools, both without customer data:
- get_branch_hours: a read-only lookup with a typed result.
- book_branch_appointment: asks the user to confirm, using an input-required result.

You build the real LedgerGate tools from Section 2 onwards.
"""

import os

from mcp.server import CacheHint, MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.request_state import RequestStateSecurity
from mcp.server.transport_security import TransportSecuritySettings
from mcp.shared.exceptions import MCPError
from mcp.types import (
    INVALID_PARAMS,
    MISSING_REQUIRED_CLIENT_CAPABILITY,
    ClientCapabilities,
    ElicitationCapability,
    ElicitRequest,
    ElicitRequestFormParams,
    ElicitResult,
    FormElicitationCapability,
    InputRequiredResult,
    MissingRequiredClientCapabilityErrorData,
    ToolAnnotations,
)
from pydantic import BaseModel, Field
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from ledgergate.branches import BRANCHES, BranchHours
from ledgergate.modern_only import ModernOnly

SERVER_NAME = "ledgergate"
SERVER_VERSION = "0.1.0"
TOOLS_LIST_TTL_MS = 300_000



def _request_state_security() -> RequestStateSecurity | None:
    """Every copy of the server must share this key, or a retry that reaches another copy fails.

    Without the variable the SDK makes a random key per process, which is fine for one copy.
    """
    secret = os.environ.get("LEDGERGATE_REQUEST_STATE_SECRET", "")
    return RequestStateSecurity(keys=[secret.encode()]) if secret else None


mcp = MCPServer(
    SERVER_NAME,
    title="LedgerGate",
    version=SERVER_VERSION,
    instructions="Preview server for a fictional retail bank. All data is synthetic.",
    cache_hints={"tools/list": CacheHint(ttl_ms=TOOLS_LIST_TTL_MS, scope="public")},
    request_state_security=_request_state_security(),
)


class Appointment(BaseModel):
    branch_code: str = Field(description="Branch code of the appointment")
    topic: str = Field(description="What the appointment is about")
    status: str = Field(description="booked or cancelled")


def _find_branch(branch_code: str) -> BranchHours:
    branch = BRANCHES.get(branch_code)
    if branch is None:
        known = ", ".join(sorted(BRANCHES))
        raise ToolError(f"Unknown branch code {branch_code!r}. Known codes: {known}.")
    return branch


def _require_form_elicitation(ctx: Context) -> None:
    """Refuse to ask the user anything unless the client said it can show a form."""
    capabilities = ctx.client_capabilities
    elicitation = capabilities.elicitation if capabilities is not None else None
    if elicitation is not None and (elicitation.form is not None or elicitation.url is None):
        return
    required = ClientCapabilities(elicitation=ElicitationCapability(form=FormElicitationCapability()))
    data = MissingRequiredClientCapabilityErrorData(required_capabilities=required)
    raise MCPError(
        code=MISSING_REQUIRED_CLIENT_CAPABILITY,
        message="book_branch_appointment needs a client that supports form elicitation",
        data=data.model_dump(by_alias=True, mode="json", exclude_none=True),
    )


@mcp.tool(
    title="Get branch opening hours",
    annotations=ToolAnnotations(
        read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
    ),
)
def get_branch_hours(
    branch: str = Field(description="Branch code, for example LG-001"),
) -> BranchHours:
    """Look up the opening hours of one LedgerGate branch by its branch code."""
    return _find_branch(branch)


@mcp.tool(
    title="Book a branch appointment",
    annotations=ToolAnnotations(
        read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False
    ),
    structured_output=True,
)
async def book_branch_appointment(
    ctx: Context,
    branch: str = Field(description="Branch code, for example LG-001"),
    topic: str = Field(description="What the customer wants to discuss"),
) -> Appointment | InputRequiredResult:
    """Book an appointment at a LedgerGate branch. The user is asked to confirm first."""
    _require_form_elicitation(ctx)
    hours = _find_branch(branch)
    if ctx.input_responses is None:
        question = ElicitRequest(
            params=ElicitRequestFormParams(
                message=f"Book an appointment at {hours.name} about {topic}?",
                requested_schema={
                    "type": "object",
                    "properties": {
                        "confirm": {"type": "boolean", "title": "Confirm the appointment"}
                    },
                    "required": ["confirm"],
                },
            )
        )
        return InputRequiredResult(
            input_requests={"confirm": question},
            request_state=f"appointment:{branch}",
        )
    if ctx.request_state != f"appointment:{branch}":
        # Answers without the state we issued for this branch are not trusted. The SDK has
        # already checked the integrity of any state that was sent; a missing one is our job.
        raise MCPError(code=INVALID_PARAMS, message="Invalid or expired requestState")
    answer = ctx.input_responses.get("confirm")
    confirmed = (
        isinstance(answer, ElicitResult)
        and answer.action == "accept"
        and bool((answer.content or {}).get("confirm"))
    )
    status = "booked" if confirmed else "cancelled"
    return Appointment(branch_code=branch, topic=topic, status=status)


@mcp.custom_route("/healthz", methods=["GET"])
async def healthz(request: Request) -> Response:
    return JSONResponse({"status": "ok", "server": SERVER_NAME, "version": SERVER_VERSION})


def _allowed_hosts() -> list[str]:
    """Host names this server answers to, on any port. Anything else gets a 421."""
    raw = os.environ.get(
        "LEDGERGATE_ALLOWED_HOSTS",
        "localhost:*,127.0.0.1:*,[::1]:*,ledgergate:*,host.docker.internal:*",
    )
    return [host.strip() for host in raw.split(",") if host.strip()]


app = mcp.streamable_http_app(
    json_response=True,
    transport_security=TransportSecuritySettings(allowed_hosts=_allowed_hosts()),
)
app.add_middleware(
    ModernOnly,
    tool_names=(get_branch_hours.__name__, book_branch_appointment.__name__),
)
