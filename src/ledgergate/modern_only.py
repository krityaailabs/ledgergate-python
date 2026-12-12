"""Two checks the specification asks for that the Python SDK does not make for us.

1. Serve one protocol revision only. The SDK answers both the 2026-07-28 revision and
   the older handshake-based revisions on the same endpoint, with no switch to turn the
   older ones off. LedgerGate speaks 2026-07-28 only.
2. Treat a call to a tool that does not exist as a protocol error (invalid params).
   The SDK reports it as a failed tool instead.

Both are refused here, before the SDK sees the request.
"""

import json
from collections.abc import Collection
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

SUPPORTED_VERSIONS = ["2026-07-28"]
INVALID_PARAMS = -32602
HEADER_MISMATCH = -32020
UNSUPPORTED_PROTOCOL_VERSION = -32022


class ModernOnly:
    def __init__(self, app: ASGIApp, tool_names: Collection[str], path: str = "/mcp") -> None:
        self.app = app
        self.tool_names = frozenset(tool_names)
        self.path = path

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] != self.path or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return

        body = await read_body(receive)
        request = parse_body(body)
        headers = {name.decode("latin-1").lower(): value.decode("latin-1")
                   for name, value in scope["headers"]}
        error = self._check(headers.get("mcp-protocol-version"), request)
        if error is None:
            await self.app(scope, replay_body(body, receive), send)
            return

        reply = json.dumps({"jsonrpc": "2.0", "id": request.get("id"), "error": error}).encode()
        await send({
            "type": "http.response.start",
            "status": 400,
            "headers": [(b"content-type", b"application/json"),
                        (b"content-length", str(len(reply)).encode())],
        })
        await send({"type": "http.response.body", "body": reply})

    def _check(self, requested: str | None, request: dict[str, Any]) -> dict[str, Any] | None:
        if request.get("method") == "initialize":
            # Section 10.9: an old client opens with initialize, usually with none of the 2026-07-28 headers.
            # A server that speaks only modern versions SHOULD name them in any error to initialize
            # (MCP versioning, "Backward Compatibility"), so this answer comes before the header checks.
            params = request.get("params")
            asked = params.get("protocolVersion") if isinstance(params, dict) else None
            asked = asked if isinstance(asked, str) else ""
            return {"code": UNSUPPORTED_PROTOCOL_VERSION,
                    "message": f"Unsupported protocol version {asked}: this server does not support the "
                               f"initialize handshake; supported protocol versions: {', '.join(SUPPORTED_VERSIONS)}",
                    "data": {"supported": SUPPORTED_VERSIONS, "requested": asked}}
        if requested is None:
            return {"code": HEADER_MISMATCH,
                    "message": "Header mismatch: the MCP-Protocol-Version header is required"}
        if requested not in SUPPORTED_VERSIONS:
            return {"code": UNSUPPORTED_PROTOCOL_VERSION,
                    "message": f"Unsupported protocol version {requested}",
                    "data": {"supported": SUPPORTED_VERSIONS, "requested": requested}}
        params = request.get("params")
        if request.get("method") == "tools/call" and isinstance(params, dict):
            name = params.get("name")
            if not isinstance(name, str):          # a list, an object, a number or nothing: as on the Java track
                return {"code": INVALID_PARAMS, "message": "Malformed CallToolRequest: the tool name must be a string"}
            if name not in self.tool_names:
                return {"code": INVALID_PARAMS, "message": f"Unknown tool: {name}"}
        return None


async def read_body(receive: Receive) -> bytes:
    chunks: list[bytes] = []
    while True:
        message: Message = await receive()
        if message["type"] != "http.request":
            break
        chunks.append(message.get("body", b""))
        if not message.get("more_body", False):
            break
    return b"".join(chunks)


def parse_body(body: bytes) -> dict[str, Any]:
    try:
        parsed = json.loads(body)
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def replay_body(body: bytes, receive: Receive) -> Receive:
    """Hand the body we already read to the SDK as if it had just arrived.

    After that, pass the real channel through, so a long-lived reply (the stream opened
    by subscriptions/listen) stays open until the client really disconnects.
    """
    sent = False

    async def replay() -> Message:
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        return await receive()

    return replay
