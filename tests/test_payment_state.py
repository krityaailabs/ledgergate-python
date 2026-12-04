"""Our own check of a payment's requestState, apart from the SDK's.

The Python SDK also binds the arguments into the state it seals, so over HTTP a confirmation reused
for a different request is refused before our check runs. These tests call our check directly, so
they fail if it stops comparing the caller, the client or the request digest.
"""

import json

import pytest
from mcp.shared.exceptions import MCPError
from mcp.types import INVALID_PARAMS

from ledgergate.tools.payments import read_state, request_digest

ARGS = {"customer_id": "C-1004", "from_account_id": "A-2006", "to_account_id": "A-2007",
        "amount": "5.00", "reference": "state test", "idempotency_key": "state-test-0001"}


DARA = "0d000000-0000-4000-8000-000000001004"     # the signed-in user: the token's "sub"
LAB_CLIENT = "ledgergate-lab"                     # the client she signed in with: the token's "azp"


def state(**changes: str) -> str:
    body = {"kind": "payment", "nonce": "n1", "caller": DARA, "client": LAB_CLIENT, "digest": request_digest(ARGS)}
    return json.dumps(body | changes)


def test_a_state_for_this_caller_and_request_is_accepted() -> None:
    assert read_state(state(), request_digest(ARGS), DARA, LAB_CLIENT) == "n1"


@pytest.mark.parametrize("raw", [
    state(digest=request_digest(ARGS | {"amount": "500.00"})),   # confirmed a different request
    state(caller="0d000000-0000-4000-8000-000000001001"),        # confirmed by another signed-in user
    state(caller="C-1004"),                                        # the Section 3 stand-in is not a user
    state(client="http://client-site/budget-helper.json"),         # asked through another client (Section 5)
    json.dumps({"kind": "payment", "nonce": "n1", "caller": DARA,  # a Section 4 state, which names no client
                "digest": request_digest(ARGS)}),
    state(kind="booking"),                                         # not a payment's state
    "not json", None,
])
def test_any_other_state_is_refused(raw: str | None) -> None:
    with pytest.raises(MCPError) as refused:
        read_state(raw, request_digest(ARGS), DARA, LAB_CLIENT)
    assert refused.value.error.code == INVALID_PARAMS
    assert refused.value.error.message == "Invalid or expired requestState"
