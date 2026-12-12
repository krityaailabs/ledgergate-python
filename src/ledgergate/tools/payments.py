"""Payment tools: move money from one of the signed-in customer's accounts to another account."""

import hashlib
import json
import re
import secrets
import threading
from decimal import Decimal

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.shared.exceptions import MCPError
from mcp.types import (
    INVALID_PARAMS,
    INVALID_REQUEST,
    ElicitRequest,
    ElicitRequestFormParams,
    ElicitResult,
    InputRequiredResult,
    ToolAnnotations,
)
from pydantic import Field

from ledgergate import audit
from ledgergate.auth import signed_in_client, signed_in_subject
from ledgergate.bank.data import ACCOUNTS, CUSTOMERS
from ledgergate.bank.ledger import post_payment
from ledgergate.bank.models import Payment
from ledgergate.tools.accounts import UNKNOWN_ACCOUNT, UNKNOWN_CUSTOMER, own_customer
from ledgergate.tools.forms import require_form_elicitation
from ledgergate.validation import reference_problem

NOT_THEIRS = "Account '{}' does not belong to customer '{}'."
SAME_ACCOUNT = "The two accounts must be different."
FROZEN = "Account '{}' is frozen and accepts no payments."
BAD_AMOUNT = "amount must be a positive decimal with two places, for example 25.00."
BAD_REFERENCE = "reference must be 1 to 40 characters."
BAD_KEY = "idempotency_key must be 8 to 64 letters, digits or dashes."
CURRENCY = "Both accounts must use the same currency."
NOT_ENOUGH = "Not enough money in '{}': balance {}, payment {}."
KEY_REUSED = "This idempotency key was already used for a different payment."
NOT_RECORDED = "The payment was not made: it could not be recorded. Try again later."

# (customer_id, idempotency_key) -> (request digest, result). In this process only (one copy: see Section 3).
_DONE: dict[tuple[str, str], tuple[str, Payment]] = {}
_USED: set[str] = set()            # nonces of confirmations already answered (one copy only)
_DONE_LOCK = threading.RLock()   # held from the lookup to the stored result: two calls with one key
#                                  cannot both pay


def request_digest(args: dict) -> str:
    """SHA-256 of the tool name and every argument except the idempotency key, as canonical JSON."""
    body = {k: v for k, v in args.items() if k != "idempotency_key"}
    text = json.dumps({"tool": "make_payment", "arguments": body}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def check_payment(args: dict) -> Decimal:
    """Every check that needs no confirmation. Returns the amount, or raises a tool error."""
    customer, src, dst = args["customer_id"], args["from_account_id"], args["to_account_id"]
    if customer not in CUSTOMERS:
        raise ToolError(UNKNOWN_CUSTOMER.format(customer))
    for account_id in (src, dst):
        if account_id not in ACCOUNTS:
            raise ToolError(UNKNOWN_ACCOUNT.format(account_id))
    if ACCOUNTS[src]["customer_id"] != customer:
        raise ToolError(NOT_THEIRS.format(src, customer))
    if src == dst:
        raise ToolError(SAME_ACCOUNT)
    for account_id in (src, dst):
        if ACCOUNTS[account_id]["status"] == "frozen":
            raise ToolError(FROZEN.format(account_id))
    if not re.fullmatch(r"[0-9]+\.[0-9]{2}", args["amount"]) or Decimal(args["amount"]) <= 0:
        raise ToolError(BAD_AMOUNT)
    if not 1 <= len(args["reference"]) <= 40:
        raise ToolError(BAD_REFERENCE)
    # A reference lands in the payee's history, where their assistant's model reads it (lecture 8.3).
    if problem := reference_problem(args["reference"]):
        raise ToolError(problem)
    if not re.fullmatch(r"[A-Za-z0-9-]{8,64}", args["idempotency_key"]):
        raise ToolError(BAD_KEY)
    if ACCOUNTS[src]["currency"] != ACCOUNTS[dst]["currency"]:
        raise ToolError(CURRENCY)
    amount = Decimal(args["amount"])
    if Decimal(ACCOUNTS[src]["balance"]) < amount:
        raise ToolError(NOT_ENOUGH.format(src, ACCOUNTS[src]["balance"], args["amount"]))
    return amount


def _slot(args: dict) -> tuple[str, str]:
    """Keys belong to a customer: another customer's key is a different key."""
    return args["customer_id"], args["idempotency_key"]


def earlier_result(args: dict, digest: str) -> Payment | None:
    """The stored result if this exact payment was made before with this key; otherwise None."""
    with _DONE_LOCK:
        seen = _DONE.get(_slot(args))
    return seen[1] if seen is not None and seen[0] == digest else None


def check_key_unused(args: dict) -> None:
    """After every other check: a key already used for a different payment is refused."""
    with _DONE_LOCK:
        if _slot(args) in _DONE:
            raise ToolError(KEY_REUSED)


def remember(args: dict, digest: str, result: Payment) -> Payment:
    """Store the result under its key. A key that already holds a different payment is refused."""
    with _DONE_LOCK:
        seen = _DONE.setdefault(_slot(args), (digest, result))
        if seen[0] != digest:
            raise ToolError(KEY_REUSED)
        return seen[1]


def execute(args: dict, digest: str) -> Payment:
    amount = check_payment(args)            # checked again: balances may have changed meanwhile
    check_key_unused(args)
    # Section 12.3: no record, no payment. The record is written before any money moves.
    try:
        audit.payment_authorised(args)
    except audit.AuditUnavailable:
        raise ToolError(NOT_RECORDED) from None
    payment_id, balance = post_payment(args["from_account_id"], args["to_account_id"], amount,
                                       args["reference"])
    return remember(args, digest, Payment(
        payment_id=payment_id, status="completed", from_account_id=args["from_account_id"],
        to_account_id=args["to_account_id"], amount=args["amount"],
        currency=ACCOUNTS[args["from_account_id"]]["currency"], reference=args["reference"],
        balance_after=balance))


def ask_to_confirm(args: dict, digest: str, caller: str, client: str) -> InputRequiredResult:
    """Round one: the question for the user, and a state that names the caller, the client the user answers
    in, and this exact request."""
    acc = ACCOUNTS[args["from_account_id"]]
    # check_payment ran first: a reference holds no double quote, so the quotes below cannot be broken out of.
    question = ElicitRequest(params=ElicitRequestFormParams(
        message=(f"Pay {args['amount']} {acc['currency']} from {args['from_account_id']} to "
                 f"{args['to_account_id']}, reference \"{args['reference']}\"?"),
        requested_schema={"type": "object",
                          "properties": {"confirm": {"type": "boolean", "title": "Confirm the payment"}},
                          "required": ["confirm"]},
    ))
    state = {"kind": "payment", "nonce": secrets.token_hex(16), "caller": caller, "client": client,
             "digest": digest}
    # The SDK seals this (integrity, and the 120-second expiry); we check what it says on the retry.
    return InputRequiredResult(input_requests={"confirm": question},
                               request_state=json.dumps(state, separators=(",", ":")))


def read_state(raw: str | None, digest: str, caller: str, client: str) -> str:
    """Round two: the state must be ours, for this caller, through the same client, and this exact request.
    Returns its nonce."""
    try:
        state = json.loads(raw or "")
        ok = (state.get("kind") == "payment" and state.get("caller") == caller
              and state.get("client") == client and state.get("digest") == digest and isinstance(state.get("nonce"), str))
    except (ValueError, AttributeError):
        ok = False
    if not ok:
        raise MCPError(code=INVALID_PARAMS, message="Invalid or expired requestState")
    return state["nonce"]


def register(mcp: MCPServer) -> list[str]:
    @mcp.tool(
        title="Make a payment",
        # Hints for the client, not guarantees: money leaving an account cannot be undone (destructive),
        # and the same idempotency_key makes the same payment once (idempotent).
        annotations=ToolAnnotations(
            read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False
        ),
        structured_output=True,
    )
    async def make_payment(
        ctx: Context,
        customer_id: str = Field(description="The customer making the payment, for example C-1004"),
        from_account_id: str = Field(description="Account the money leaves; it must be the customer's"),
        to_account_id: str = Field(description="Account the money arrives in"),
        amount: str = Field(description="Decimal string with two places, for example 25.00"),
        reference: str = Field(
            description="Reference the customer sees: 1 to 40 letters, digits, spaces or . , ' / & ( ) -"
        ),
        idempotency_key: str = Field(
            description="Unique per payment, 8 to 64 letters, digits or dashes; reuse it to retry safely"
        ),
    ) -> Payment | InputRequiredResult:
        """Move money from one of the customer's accounts to another account, after the user confirms.

        Use it only when the customer has asked to pay. Pass the same idempotency_key when you retry
        the same payment, and it is made once.
        """
        args = {"customer_id": customer_id, "from_account_id": from_account_id,
                "to_account_id": to_account_id, "amount": amount, "reference": reference,
                "idempotency_key": idempotency_key}
        digest = request_digest(args)
        caller = signed_in_subject()        # who signed in: the "sub" of the access token
        client = signed_in_client()         # and through which client: its "azp"
        if caller is None or client is None:  # cannot happen over HTTP: /mcp refuses a request without a token
            raise MCPError(code=INVALID_REQUEST, message="make_payment needs a signed-in user")
        if not ctx.input_responses:         # none, or empty: round one on both tracks, never read as a "no"
            # The customer is the signed-in one; another customer's id is answered as an unknown one.
            if customer_id != own_customer():
                raise ToolError(UNKNOWN_CUSTOMER.format(customer_id))
            # Round one, or a client asking again after a lost reply: the idempotency key answers.
            earlier = earlier_result(args, digest)
            if earlier is not None:
                return earlier
            check_payment(args)
            check_key_unused(args)
            require_form_elicitation(ctx, "make_payment")
            return ask_to_confirm(args, digest, caller, client)
        # Round two: the answer is only as good as the state it came with.
        nonce = read_state(ctx.request_state, digest, caller, client)
        with _DONE_LOCK:                    # a confirmation is single-use
            if nonce in _USED:
                raise MCPError(code=INVALID_PARAMS, message="Invalid or expired requestState")
            _USED.add(nonce)
        answer = ctx.input_responses.get("confirm")
        confirmed = (isinstance(answer, ElicitResult) and answer.action == "accept"
                     and bool((answer.content or {}).get("confirm")))
        with _DONE_LOCK:
            earlier = earlier_result(args, digest)
            if earlier is not None:
                return earlier
            if not confirmed:
                return remember(args, digest, Payment(
                    payment_id=None, status="cancelled", from_account_id=from_account_id,
                    to_account_id=to_account_id, amount=amount,
                    currency=ACCOUNTS[from_account_id]["currency"], reference=reference,
                    balance_after=None))
            return execute(args, digest)

    return [make_payment.__name__]
