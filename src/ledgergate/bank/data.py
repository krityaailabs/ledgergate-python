"""Loads the bank's synthetic data from bank.json, which both tracks share."""

import json
from importlib.resources import files

from ledgergate.bank.models import Account, AccountSummary, Transaction

_RAW = json.loads(files("ledgergate.bank").joinpath("bank.json").read_text(encoding="utf-8"))

CUSTOMERS: dict[str, dict] = {c["customer_id"]: c for c in _RAW["customers"]}
ACCOUNTS: dict[str, dict] = {a["account_id"]: a for a in _RAW["accounts"]}
TRANSACTIONS: dict[str, list[dict]] = _RAW["transactions"]


def account(account_id: str) -> Account | None:
    raw = ACCOUNTS.get(account_id)
    return Account.model_validate(raw) if raw else None


def accounts_of(customer_id: str) -> list[AccountSummary]:
    """The customer's accounts, in account-id order."""
    return [AccountSummary.model_validate(a) for a in ACCOUNTS.values() if a["customer_id"] == customer_id]


def transactions_of(account_id: str) -> list[Transaction]:
    """All of an account's transactions, newest first (the order of bank.json)."""
    return [Transaction.model_validate(t) for t in TRANSACTIONS.get(account_id, [])]
