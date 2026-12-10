"""Lecture 8.2: no tool definition changes without a reviewer seeing it.

The fingerprints of every tool definition must equal the reviewed ones in security/tools.lock.json. A change to a
description, a parameter, a schema or a hint fails this test until the lock file is updated in the same change
(`uv run python -m ledgergate.tool_lock --write`), where the reviewer sees both.
"""

from ledgergate.tool_lock import current, reviewed


def test_tool_definitions_match_the_reviewed_fingerprints() -> None:
    found, expected = current(), reviewed()
    added = sorted(set(found) - set(expected))
    removed = sorted(set(expected) - set(found))
    changed = sorted(name for name in set(found) & set(expected) if found[name] != expected[name])
    assert not (added or removed or changed), (
        f"tool definitions differ from security/tools.lock.json: added {added}, removed {removed}, "
        f"changed {changed}. Review the change, then run: uv run python -m ledgergate.tool_lock --write")
