"""Check LedgerGate's audit log the way an auditor would: with a separate program, standard library only.

    python verify_audit.py <audit file>

Walks the file from the first record. Each record must hash to its own "hash" (SHA-256 of its canonical JSON
without "hash"), and its "prev" must be the hash of the record before it (64 zeros for the first). Prints how many
records are intact, or the first record where the chain breaks. Exit code 0 when intact, 1 when broken.
"""

import hashlib
import json
import sys

GENESIS = "0" * 64


def canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def check(lines: list[str]) -> tuple[int, str | None]:
    """(records checked, None) when intact; (the broken record's number, why) when not."""
    prev = GENESIS
    count = 0
    for count, line in enumerate((line for line in lines if line.strip()), start=1):
        try:
            record = json.loads(line)
        except ValueError:
            return count, "not a JSON record"
        if record.get("prev") != prev:
            return count, "its prev does not match the record before it"
        body = {k: v for k, v in record.items() if k != "hash"}
        if hashlib.sha256(canonical(body)).hexdigest() != record.get("hash"):
            return count, "its contents do not match its hash"
        prev = record["hash"]
    return count, None


def main() -> int:
    with open(sys.argv[1], encoding="utf-8") as file:
        number, problem = check(file.read().splitlines())
    if problem is None:
        print(f"{number} records, chain intact")
        return 0
    print(f"record {number}: chain broken ({problem})")
    return 1


if __name__ == "__main__":
    sys.exit(main())
