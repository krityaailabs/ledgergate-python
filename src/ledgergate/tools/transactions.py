"""Transaction tools: an account's history, one page at a time."""

import base64
import binascii

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from ledgergate.bank.data import account, transactions_of
from ledgergate.bank.models import TransactionPage
from ledgergate.tools.accounts import READ_ONLY, UNKNOWN_ACCOUNT, own_customer

MAX_LIMIT = 50
BAD_LIMIT = f"limit must be between 1 and {MAX_LIMIT}."
BAD_CURSOR = "This cursor is not valid for this account. Start again without a cursor."


def make_cursor(account_id: str, offset: int) -> str:
    """Opaque to the client: where the next page starts. Not a secret, and not signed."""
    return base64.urlsafe_b64encode(f"{account_id}:{offset}".encode()).decode().rstrip("=")


def read_cursor(cursor: str, account_id: str, total: int) -> int:
    """The offset a cursor points at, or a tool error if it was not made for this account.

    A cursor this server made always points inside the list; anything else is refused the same way.
    """
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        owner, _, offset = base64.urlsafe_b64decode(padded).decode().rpartition(":")
        if owner != account_id or not (offset.isascii() and offset.isdigit()) or not 0 <= int(offset) < total:
            raise ValueError
        return int(offset)
    except (ValueError, binascii.Error, UnicodeDecodeError):
        raise ToolError(BAD_CURSOR) from None


def register(mcp: MCPServer) -> list[str]:
    @mcp.tool(title="List an account's transactions", annotations=READ_ONLY)
    def list_transactions(
        account_id: str = Field(description="Account id, for example A-2001"),
        limit: int = Field(default=10, strict=True, description=f"Transactions per page, 1 to {MAX_LIMIT}"),
        cursor: str | None = Field(
            default=None, description="next_cursor from the previous page; leave out for the first"
        ),
    ) -> TransactionPage:
        """An account's transactions, newest first, one page at a time.

        Use it when the customer asks what was paid in or out. Pass the account id. To read on, pass
        the next_cursor from the previous page; it is null on the last page.
        """
        customer = own_customer()                      # the token's customer, never an argument
        found = account(account_id)
        if found is None or found.customer_id != customer:       # someone else's account is "unknown"
            raise ToolError(UNKNOWN_ACCOUNT.format(account_id))
        if not 1 <= limit <= MAX_LIMIT:
            raise ToolError(BAD_LIMIT)
        rows = transactions_of(account_id)
        start = read_cursor(cursor, account_id, len(rows)) if cursor else 0
        end = start + limit
        next_cursor = make_cursor(account_id, end) if end < len(rows) else None
        return TransactionPage(transactions=rows[start:end], next_cursor=next_cursor)

    return [list_transactions.__name__]
