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
