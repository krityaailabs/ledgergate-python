"""Branch tools from the Section 1 preview: opening hours, and a booking that asks the user first."""

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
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

from ledgergate.bank.branches import BRANCHES, BranchHours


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


def register(mcp: MCPServer) -> list[str]:
    @mcp.tool(
        title="Get branch opening hours",
        annotations=ToolAnnotations(
            read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
        ),
    )
    def get_branch_hours(
        branch: str = Field(description="Branch code, for example LG-001"),
    ) -> BranchHours:
        """Opening hours of one LedgerGate branch: weekday times and whether it opens on Saturday.

        Use it when the customer asks when a branch is open. Pass the branch code, for example LG-001.
        """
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
        """Book an appointment at a LedgerGate branch, about a topic the customer names.

        The user is asked to confirm before anything is booked. Pass the branch code and the topic.
        """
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

    return [get_branch_hours.__name__, book_branch_appointment.__name__]
