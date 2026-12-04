"""Account tools: read-only lookups on the bank's accounts."""

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from ledgergate.bank.data import CUSTOMERS, account, accounts_of
from ledgergate.bank.models import Account, AccountList

# Errors a model can act on: say what was wrong and what to do next (lecture 2.6).
UNKNOWN_CUSTOMER = "Unknown customer '{}'. Customer ids look like C-1001."
UNKNOWN_ACCOUNT = "Unknown account '{}'. Call list_accounts with the customer id to see their accounts."

READ_ONLY = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)


def register(mcp: MCPServer) -> list[str]:
    @mcp.tool(title="List a customer's accounts", annotations=READ_ONLY)
    def list_accounts(
        customer_id: str = Field(description="Customer id, for example C-1001"),
    ) -> AccountList:
        """List one customer's accounts, with each account's type, currency and balance.

        Use it first when you know the customer but not the account. Pass the customer id, for
        example C-1001.
        """
        if customer_id not in CUSTOMERS:
            raise ToolError(UNKNOWN_CUSTOMER.format(customer_id))
        return AccountList(accounts=accounts_of(customer_id))

    @mcp.tool(title="Get one account", annotations=READ_ONLY)
    def get_account(
        account_id: str = Field(description="Account id, for example A-2001"),
    ) -> Account:
        """One account in full: owner, type, currency, balance, and whether it is open or frozen.

        Use it when you have an account id and need its balance or status. Pass the account id,
        for example A-2001.
        """
        found = account(account_id)
        if found is None:
            raise ToolError(UNKNOWN_ACCOUNT.format(account_id))
        return found

    return [list_accounts.__name__, get_account.__name__]
