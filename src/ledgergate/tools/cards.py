"""Card tools: the signed-in customer's cards, from the bank's Cards service."""

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from ledgergate.bank.models import CardList
from ledgergate.cards_client import CardsUnavailable, cards_for
from ledgergate.tools.accounts import READ_ONLY, own_customer

CARDS_UNAVAILABLE = "The Cards service is unavailable. Try again later."


def register(mcp: MCPServer) -> list[str]:
    @mcp.tool(title="List your cards", annotations=READ_ONLY, structured_output=True)
    async def list_cards() -> CardList:
        """List the signed-in customer's cards: id, account, type, last four digits and status.

        Use it when the customer asks about their cards, for example whether one is blocked. It takes no
        arguments: the cards are the signed-in customer's own.
        """
        own_customer()                          # the sign-in must be linked to a customer
        token = get_access_token()              # present on every request that reaches a tool (BearerGuard)
        try:
            cards = await cards_for(token.token)
        except CardsUnavailable:
            raise ToolError(CARDS_UNAVAILABLE) from None
        return CardList(cards=cards)

    return [list_cards.__name__]
