"""Transaction tools: an account's history, one page at a time."""

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from ledgergate.bank.data import account, transactions_of
from ledgergate.bank.models import TransactionPage
from ledgergate.tools.accounts import READ_ONLY, UNKNOWN_ACCOUNT

MAX_LIMIT = 50
BAD_LIMIT = f"limit must be between 1 and {MAX_LIMIT}."


def register(mcp: MCPServer) -> list[str]:
    @mcp.tool(title="List an account's transactions", annotations=READ_ONLY)
    def list_transactions(
        account_id: str = Field(description="Account id, for example A-2001"),
        limit: int = Field(default=10, description=f"Transactions per page, 1 to {MAX_LIMIT}"),
        cursor: str | None = Field(
            default=None, description="next_cursor from the previous page; leave out for the first"
        ),
    ) -> TransactionPage:
        """List an account's transactions, newest first, one page at a time."""
        if account(account_id) is None:
            raise ToolError(UNKNOWN_ACCOUNT.format(account_id))
        if not 1 <= limit <= MAX_LIMIT:
            raise ToolError(BAD_LIMIT)
        rows = transactions_of(account_id)
        # TODO(lab s02): read the cursor, return the next page, and set next_cursor.
        return TransactionPage(transactions=rows[:limit], next_cursor=None)

    return [list_transactions.__name__]
