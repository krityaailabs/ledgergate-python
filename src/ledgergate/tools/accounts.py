"""Account tools: read-only lookups on the bank's accounts."""

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from ledgergate.bank.data import account, accounts_of
from ledgergate.bank.models import Account, AccountList

READ_ONLY = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)


def register(mcp: MCPServer) -> list[str]:
    @mcp.tool(title="List a customer's accounts", annotations=READ_ONLY)
    def list_accounts(
        customer_id: str = Field(description="Customer id, for example C-1001"),
    ) -> AccountList:
        """List the accounts of one customer, with each account's type, currency and balance."""
        return AccountList(accounts=accounts_of(customer_id))

    @mcp.tool(title="Get one account", annotations=READ_ONLY)
    def get_account(
        account_id: str = Field(description="Account id, for example A-2001"),
    ) -> Account:
        """Get one account: its owner, type, currency, balance and whether it is open or frozen."""
        return account(account_id)

    return [list_accounts.__name__, get_account.__name__]
