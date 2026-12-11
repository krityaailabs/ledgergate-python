"""Statement tool (release 1.0): one account's transactions for one calendar month, with the totals."""

import re
from decimal import Decimal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from ledgergate.bank.data import account, transactions_of
from ledgergate.bank.models import Statement
from ledgergate.tools.accounts import READ_ONLY, UNKNOWN_ACCOUNT, own_customer

MONTH = re.compile(r"\d{4}-(0[1-9]|1[0-2])")
BAD_MONTH = "month must look like 2026-11 (year, then month)."


def register(mcp: MCPServer) -> list[str]:
    @mcp.tool(title="Get a monthly statement", annotations=READ_ONLY)
    def get_statement(
        account_id: str = Field(description="Account id, for example A-2001"),
        month: str = Field(description="The month, YYYY-MM, for example 2026-11"),
    ) -> Statement:
        """One account's statement for one calendar month: its transactions, oldest first, and the totals in and out.

        Use it when the customer asks for a statement or a monthly summary. Pass the account id and the month,
        for example A-2001 and 2026-11.
        """
        customer = own_customer()                       # the token's customer, never an argument
        found = account(account_id)
        if found is None or found.customer_id != customer:       # someone else's account is "unknown"
            raise ToolError(UNKNOWN_ACCOUNT.format(account_id))
        if not MONTH.fullmatch(month):
            raise ToolError(BAD_MONTH)
        rows = [t for t in reversed(transactions_of(account_id)) if t.booked_on.startswith(month + "-")]
        money_in = sum((Decimal(t.amount) for t in rows if Decimal(t.amount) > 0), Decimal(0))
        money_out = sum((-Decimal(t.amount) for t in rows if Decimal(t.amount) < 0), Decimal(0))
        return Statement(account_id=account_id, month=month, currency=found.currency, transactions=rows,
                         money_in=f"{money_in:.2f}", money_out=f"{money_out:.2f}")

    return [get_statement.__name__]
