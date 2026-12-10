"""Payment requests from a link (lecture 8.7): the first LedgerGate tool that reaches outside the bank.

The link is fetched under the rules in ledgergate/outbound.py. What comes back was written by someone outside
the bank, so every field is checked like tool input before the model sees it.
"""

import asyncio
import re

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from ledgergate.bank.models import PaymentRequest
from ledgergate.outbound import Refused, fetch_json
from ledgergate.tools.accounts import own_customer
from ledgergate.validation import reference_problem

# Read-only, but open world: it reaches a site outside the bank (lecture 3.5's hints).
OPEN_WORLD_READ = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=True
)
FIELDS = {
    "merchant": re.compile(r"[A-Za-z0-9 .,'&()-]{1,60}"),
    "payee_account_id": re.compile(r"A-[0-9]{4}"),
    "amount": re.compile(r"[0-9]{1,7}\.[0-9]{2}"),
    "currency": re.compile(r"[A-Z]{3}"),
    "due_on": re.compile(r"20[0-9]{2}-[01][0-9]-[0-3][0-9]"),
}
NOT_VALID = "The payment request is not valid: {}."


def check_document(document: object) -> PaymentRequest:
    """Every field present, nothing extra, each in its expected form. The first problem found is reported."""
    if not isinstance(document, dict):
        raise ToolError(NOT_VALID.format("not an object"))
    expected = set(FIELDS) | {"reference"}
    for name in sorted(expected | set(document)):
        if name not in expected:
            raise ToolError(NOT_VALID.format("unexpected field"))
        value = document.get(name)
        if not isinstance(value, str):
            raise ToolError(NOT_VALID.format(name))
        if name == "reference":
            if reference_problem(value):
                raise ToolError(NOT_VALID.format(name))
        elif not FIELDS[name].fullmatch(value):
            raise ToolError(NOT_VALID.format(name))
    return PaymentRequest(**document)


def register(mcp: MCPServer) -> list[str]:
    @mcp.tool(title="Read a payment request", annotations=OPEN_WORLD_READ, structured_output=True)
    async def read_payment_request(
        url: str = Field(description="The payment request link the shop sent, starting with https://"),
    ) -> PaymentRequest:
        """Read a shop's payment request from its link: who asks to be paid, how much, into which account.

        Use it when the customer has a payment request link, for example from an invoice e-mail. It pays
        nothing: to pay, call make_payment with the details, and the customer is asked to confirm.
        """
        own_customer()                              # the sign-in must be linked to a customer
        try:
            document = await asyncio.to_thread(fetch_json, url)     # the fetch blocks
        except Refused as refused:
            raise ToolError(str(refused)) from None
        return check_document(document)

    return [read_payment_request.__name__]
