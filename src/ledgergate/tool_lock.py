"""Fingerprints of LedgerGate's tool definitions (lecture 8.2).

A model reads every field of a tool definition as instructions: the name, title and description, every parameter
name and description, the output schema and the hints. A change to any of them must be seen by a reviewer, so a
test compares the definitions with the reviewed fingerprints in security/tools.lock.json.

    uv run python -m ledgergate.tool_lock            prints the fingerprints of the code as it is
    uv run python -m ledgergate.tool_lock --write    writes them to the lock file (do this in the same change)
"""

import asyncio
import hashlib
import json
import sys
from pathlib import Path

LOCK_FILE = Path(__file__).resolve().parents[2] / "security" / "tools.lock.json"


def fingerprint(definition: dict) -> str:
    """SHA-256 of the whole definition as canonical JSON: every field counts, hints included."""
    text = json.dumps(definition, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


def current() -> dict[str, str]:
    """Tool name -> fingerprint, for the definitions this code would send in tools/list."""
    from ledgergate.server import mcp

    tools = asyncio.run(mcp.list_tools())
    return {t.name: fingerprint(t.model_dump(by_alias=True, mode="json", exclude_none=True))
            for t in sorted(tools, key=lambda t: t.name)}


def reviewed() -> dict[str, str]:
    return json.loads(LOCK_FILE.read_text(encoding="utf-8"))


if __name__ == "__main__":
    found = current()
    text = json.dumps(found, indent=2) + "\n"
    if "--write" in sys.argv[1:]:
        LOCK_FILE.write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {len(found)} fingerprints to {LOCK_FILE.name}")
    else:
        print(text, end="")
