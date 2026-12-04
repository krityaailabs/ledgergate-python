"""Moves money between two accounts. Everything lives in this process (one copy only: see Section 3)."""

import datetime
import threading
from decimal import Decimal

from ledgergate.bank.data import ACCOUNTS, TRANSACTIONS

_LOCK = threading.Lock()
_next_payment = [50001]


def _next_transaction_id() -> int:
    return 1 + max(int(t["transaction_id"][2:]) for rows in TRANSACTIONS.values() for t in rows)


def post_payment(from_id: str, to_id: str, amount: Decimal, reference: str) -> tuple[str, str]:
    """Debit one account, credit the other, record both. Returns (payment id, payer's new balance)."""
    with _LOCK:
        today = datetime.date.today().isoformat()
        tid = _next_transaction_id()
        for account_id, signed, other in ((from_id, -amount, to_id), (to_id, amount, from_id)):
            acc = ACCOUNTS[account_id]
            acc["balance"] = f"{Decimal(acc['balance']) + signed:.2f}"
            TRANSACTIONS.setdefault(account_id, []).insert(0, {
                "transaction_id": f"T-{tid}", "booked_on": today,
                "description": f"{reference} ({'to' if signed < 0 else 'from'} {other})",
                "amount": f"{signed:.2f}", "currency": acc["currency"], "balance_after": acc["balance"],
            })
            tid += 1
        payment_id = f"P-{_next_payment[0]}"
        _next_payment[0] += 1
        return payment_id, ACCOUNTS[from_id]["balance"]
