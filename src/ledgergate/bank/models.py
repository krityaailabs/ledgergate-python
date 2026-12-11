"""The types the bank's tools return. Money is a decimal string with two places, never a float."""

from typing import Literal

from pydantic import BaseModel, Field


class AccountSummary(BaseModel):
    account_id: str = Field(description="Account id, for example A-2001")
    type: Literal["current", "savings"] = Field(description="Kind of account")
    currency: str = Field(description="ISO 4217 currency code, for example GBP")
    balance: str = Field(description="Current balance as a decimal string, for example 1250.00")


class Account(BaseModel):
    account_id: str = Field(description="Account id, for example A-2001")
    customer_id: str = Field(description="Id of the customer who owns the account")
    type: Literal["current", "savings"] = Field(description="Kind of account")
    currency: str = Field(description="ISO 4217 currency code, for example GBP")
    balance: str = Field(description="Current balance as a decimal string, for example 1250.00")
    status: Literal["open", "frozen"] = Field(description="A frozen account accepts no payments")


class AccountList(BaseModel):
    accounts: list[AccountSummary] = Field(description="The customer's accounts")


class Transaction(BaseModel):
    transaction_id: str = Field(description="Transaction id, for example T-10023")
    booked_on: str = Field(description="Booking date, ISO 8601 (YYYY-MM-DD)")
    description: str = Field(description="What the payment was for")
    amount: str = Field(description="Signed decimal string: negative leaves the account")
    currency: str = Field(description="ISO 4217 currency code")
    balance_after: str = Field(description="Account balance after this transaction")


class TransactionPage(BaseModel):
    transactions: list[Transaction] = Field(description="One page, newest first")
    next_cursor: str | None = Field(
        default=None, description="Pass this back as cursor for the next page; null on the last page"
    )


class Payment(BaseModel):
    payment_id: str | None = Field(description="Payment id, for example P-50001; null when cancelled")
    status: Literal["completed", "cancelled"] = Field(description="completed, or cancelled by the user")
    from_account_id: str = Field(description="Account the money leaves")
    to_account_id: str = Field(description="Account the money arrives in")
    amount: str = Field(description="Decimal string with two places")
    currency: str = Field(description="ISO 4217 currency code")
    reference: str = Field(description="The payer's reference")
    balance_after: str | None = Field(
        description="Balance of the paying account after the payment; null when cancelled"
    )


class Card(BaseModel):
    card_id: str = Field(description="Card id, for example K-3004")
    account_id: str = Field(description="The account the card pays from, for example A-2006")
    type: Literal["debit", "credit"] = Field(description="Kind of card")
    last4: str = Field(description="The last four digits of the card number, never more")
    status: Literal["active", "blocked"] = Field(description="A blocked card accepts no payments")


class CardList(BaseModel):
    cards: list[Card] = Field(description="The signed-in customer's cards")


class PaymentRequest(BaseModel):
    """A shop's request to be paid, read from a link. Not a payment: make_payment still asks the user."""

    merchant: str = Field(description="The shop asking to be paid")
    payee_account_id: str = Field(description="Account the shop wants the money in, for example A-2003")
    amount: str = Field(description="Decimal string with two places, for example 42.50")
    currency: str = Field(description="ISO 4217 currency code")
    reference: str = Field(description="Reference to use for the payment")
    due_on: str = Field(description="Date the shop wants to be paid by, ISO 8601 (YYYY-MM-DD)")


class Statement(BaseModel):
    account_id: str = Field(description="Account id, for example A-2001")
    month: str = Field(description="The month, YYYY-MM")
    currency: str = Field(description="ISO 4217 currency code")
    transactions: list[Transaction] = Field(description="The month's transactions, oldest first")
    money_in: str = Field(description="Sum of the month's credits, a decimal string")
    money_out: str = Field(description="Sum of the month's debits, a positive decimal string")
