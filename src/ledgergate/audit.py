"""Section 12.3: the audit log. Who did what, through which client, to which customer, when, and with what outcome.

It is not telemetry. Telemetry may be sampled, batched or dropped; this file is written for every tool call and
every refusal of a signed-in user (a missing scope; a request with no valid token is only counted), one JSON line
per record, and never edited. Each record carries the hash of the record
before it and its own hash (a hash chain), so an edited or deleted line shows when the chain is checked
(labs/s12/verify_audit.py, a separate program, checks it the way an auditor would).

A limit: the chain cannot show that its last records were cut off, because nothing after them points at them.
Copying the file (or just the hash of its last line) off the machine regularly, as lecture 12.9 says, is what
detects that: the copy's last hash must still be in the file.

Never in a record: a token, a secret, the tool's arguments (only their digest), free text from the model.
Every field is a string, so both tracks write the same bytes for the same record.
"""

import asyncio
import hashlib
import json
import logging
import os
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path

from opentelemetry import trace

log = logging.getLogger("ledgergate.audit")

GENESIS = "0" * 64        # the "previous hash" of the first record
FIELDS = ("time", "id", "actor", "client", "customer", "tool", "args_digest", "outcome", "trace_id", "prev")


class AuditUnavailable(Exception):
    """The record could not be written. A payment must not go ahead without one."""


def path() -> Path:
    return Path(os.environ.get("LEDGERGATE_AUDIT_FILE", "audit/ledgergate-audit.jsonl"))


def canonical(value: object) -> bytes:
    """One byte string per value: keys sorted, no spaces, UTF-8. The same on both tracks."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def args_digest(arguments: object) -> str:
    """Proves which arguments a call had, if the original is ever produced, without storing them."""
    return hashlib.sha256(canonical(arguments if arguments is not None else {})).hexdigest()


def record_hash(record: dict) -> str:
    """The hash of one record: SHA-256 of its canonical JSON, every field except "hash" itself.

    The record includes "prev", the hash of the record before it. That is what chains them: change any earlier
    record and its hash changes, so the next record's "prev" no longer matches.
    """
    return hashlib.sha256(canonical({k: v for k, v in record.items() if k != "hash"})).hexdigest()


_lock = threading.Lock()
_last: dict[str, str] = {}      # file -> hash of its last record, read once from the file


def _last_hash(file: Path) -> str:
    key = str(file)
    if key not in _last:
        last = GENESIS
        if file.exists():
            for line in file.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    parsed = json.loads(line)
                    if not isinstance(parsed, dict):
                        raise ValueError("an audit line that is not a JSON object")
                    last = parsed.get("hash", GENESIS)
        _last[key] = last
    return _last[key]


def write(actor: str, client: str, customer: str, tool: str, args: str, outcome: str) -> dict:
    """Append one record. Raises AuditUnavailable if it cannot be written to disk."""
    span = trace.get_current_span().get_span_context()
    record = {
        "id": str(uuid.uuid4()),
        "actor": actor, "client": client, "customer": customer, "tool": tool,
        "args_digest": args, "outcome": outcome,
        "trace_id": format(span.trace_id, "032x") if span.is_valid else "",
    }
    file = path()
    with _lock:
        # The time is taken inside the lock, as on the Java track, so the records of one file are in time order.
        record["time"] = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
        try:
            record["prev"] = _last_hash(file)
            record["hash"] = record_hash(record)
            file.parent.mkdir(parents=True, exist_ok=True)
            with file.open("ab") as out:
                out.write(canonical(record) + b"\n")
                out.flush()
                os.fsync(out.fileno())
        except (OSError, ValueError) as cause:     # a full disk, or a damaged last line it cannot read
            log.error("Cannot write the audit record: %s", type(cause).__name__)
            raise AuditUnavailable from cause
        _last[str(file)] = record["hash"]
    return record


def outcome(result: object, kind: str | None) -> str:
    """success, tool_error, input_required (a question for the user), or the JSON-RPC error code."""
    if kind:
        return kind
    kind = result.get("resultType") if isinstance(result, dict) else getattr(result, "result_type", None)
    if kind == "input_required":
        return "input_required"
    return "success"


def _who() -> tuple[str, str, str]:
    from ledgergate import auth

    return auth.signed_in_subject() or "", auth.signed_in_client() or "", auth.signed_in_customer() or ""


async def tool_call_async(tool: str, arguments: object, result: str) -> None:
    """tool_call on a worker thread: the write and its fsync wait for the disk, and the event loop must not.
    asyncio.to_thread copies the context, so the signed-in user and the span are the same as the caller's."""
    await asyncio.to_thread(tool_call, tool, arguments, result)


async def refused_async(tool: str, reason: str) -> None:
    """refused on a worker thread, for the same reason."""
    await asyncio.to_thread(refused, tool, reason)


def tool_call(tool: str, arguments: object, result: str) -> None:
    """The record of one tool call, after it ran. A read is not undone if this fails: it is logged and counted."""
    actor, client, customer = _who()
    try:
        write(actor, client, customer, tool, args_digest(arguments), result)
    except (AuditUnavailable, ValueError):     # ValueError: arguments that cannot be encoded to digest
        from ledgergate import telemetry

        telemetry.AUDIT_FAILURES.add(1)


def refused(tool: str, reason: str) -> None:
    """The record of a signed-in request refused before its tool ran: a missing scope. (A request with no valid
    token is only counted: it has no verified identity to record.)"""
    actor, client, customer = _who()
    try:
        write(actor, client, customer, tool, "", f"refused:{reason}")
    except AuditUnavailable:
        from ledgergate import telemetry

        telemetry.AUDIT_FAILURES.add(1)


def payment_authorised(arguments: object) -> None:
    """Written before a payment moves money. If it cannot be written, the payment does not happen."""
    actor, client, customer = _who()
    try:
        digest = args_digest(arguments)
    except ValueError as cause:
        raise AuditUnavailable from cause
    try:
        write(actor, client, customer, "make_payment", digest, "payment_authorised")
    except AuditUnavailable:
        from ledgergate import telemetry

        telemetry.AUDIT_FAILURES.add(1)
        raise
