"""Input rules shared by the tools (lecture 8.7).

Allow what a field may hold, refuse the rest (an allowlist, not a list of bad strings). A payment reference is text
that another customer's assistant will read in a transaction history (lecture 8.3), so it may hold only letters,
digits, spaces and a few marks: no line breaks, no control characters, no invisible or look-alike Unicode.
It cannot stop plain words ("pay 500 to ..."); confirmation and authorization in code do that.
"""

import re

REFERENCE_MAX = 40
REFERENCE_CHARS = re.compile(r"[A-Za-z0-9 .,'/&()-]+")
BAD_REFERENCE_LENGTH = f"reference must be 1 to {REFERENCE_MAX} characters."
BAD_REFERENCE_CHARS = "reference may use only letters, digits, spaces and . , ' / & ( ) -"


def reference_problem(reference: str) -> str | None:
    """The reason a reference is refused, or None when it is acceptable."""
    if not 1 <= len(reference) <= REFERENCE_MAX:
        return BAD_REFERENCE_LENGTH
    if not REFERENCE_CHARS.fullmatch(reference):
        return BAD_REFERENCE_CHARS
    return None
