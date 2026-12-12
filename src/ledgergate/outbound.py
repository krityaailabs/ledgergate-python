"""Fetching a payment request from a link (lecture 8.7): the one place LedgerGate fetches an address it was given.

The address comes from the model, which read it in an e-mail or a web page: anyone may have written it. Without
limits, LedgerGate would fetch whatever it is pointed at, inside the bank's network too (server-side request
forgery). So every fetch goes through these rules, in this order:

1. https only (http only when LEDGERGATE_ALLOW_HTTP_FETCH=true, for the lab's plain-HTTP sites);
2. the host (with its port, if the address names one) must be on the list of known merchants, exactly
   (LEDGERGATE_PAYMENT_REQUEST_HOSTS); no user name or password in the address;
3. no redirects are followed: a redirect could lead anywhere, after the host check has passed;
4. the whole exchange must finish in FETCH_SECONDS;
5. at most MAX_BYTES are read;
6. the answer must say it is JSON, and is then checked field by field like tool input (tools/payment_requests.py).

Every refusal is one fixed sentence. The reason (an address, an error, a body) goes to the server log, never
to the caller: an error text is a way out for data too.
"""

import http.client
import json
import logging
import os
import re
import socket
import threading
import urllib.error
import urllib.request
from urllib.parse import urlsplit

log = logging.getLogger("ledgergate.outbound")

FETCH_SECONDS = 3.0
MAX_BYTES = 16 * 1024

NOT_HTTPS = "Payment request links must use https."
NOT_A_MERCHANT = "This payment request link is not from a known merchant."
REDIRECTED = "The merchant's site answered with a redirect, which is not followed."
TOO_SLOW = "The merchant's site did not answer in time."
TOO_LARGE = "The payment request is too large."
NOT_JSON = "The payment request is not JSON."
UNREADABLE = "The payment request could not be read."


class Refused(Exception):
    """A fetch that broke a rule. The message is safe to show; the details went to the log."""


def allowed_hosts() -> set[str]:
    raw = os.environ.get("LEDGERGATE_PAYMENT_REQUEST_HOSTS", "")
    return {host.strip().lower() for host in raw.split(",") if host.strip()}


def http_allowed() -> bool:
    return os.environ.get("LEDGERGATE_ALLOW_HTTP_FETCH", "").lower() == "true"


def shown(url: str) -> str:
    """The address as the log shows it: quoted, control characters escaped, any user name or password hidden."""
    return repr(re.sub(r"//[^/?#]*@", "//***@", url, count=1))


def check_address(url: str) -> None:
    """Rules 1 and 2, before any connection is made."""
    # urlsplit would quietly strip spaces at the ends and drop tabs and line breaks inside: refuse them instead.
    if url != url.strip() or any(ord(c) < 0x20 or ord(c) == 0x7F for c in url):
        raise Refused(NOT_A_MERCHANT)
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise Refused(NOT_A_MERCHANT) from None
    if parts.scheme != "https" and not (parts.scheme == "http" and http_allowed()):
        raise Refused(NOT_HTTPS)
    host = parts.hostname or ""                 # lower case, without brackets or user name
    if port is not None:
        host = f"{host}:{port}"                 # the port as a number: 0080 is 80, as on the Java track
    if host not in allowed_hosts() or parts.username is not None or parts.password is not None:
        raise Refused(NOT_A_MERCHANT)


class NoRedirects(urllib.request.HTTPRedirectHandler):
    """Rule 3: a 3xx answer is not followed. Returning None makes urllib raise it as an HTTPError."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None                     # a redirect could lead anywhere, after the host check has passed


class _Watch:
    """Rule 4: the socket of one fetch, so a timer can cut it when the whole exchange runs out of time.

    A timeout on the socket limits each read, not the whole exchange: a site that sends one byte a second would
    never trip it. So a timer shuts the socket down at the deadline, whatever the fetch is waiting for.
    """

    def __init__(self) -> None:
        self.sock: socket.socket | None = None
        self.expired = False
        self._lock = threading.Lock()

    def adopt(self, sock: socket.socket) -> None:
        with self._lock:
            self.sock = sock
            if self.expired:
                _cut(sock)

    def expire(self) -> None:
        with self._lock:
            self.expired = True
            if self.sock is not None:
                _cut(self.sock)


def _cut(sock: socket.socket) -> None:
    """End the connection now, even while another thread is waiting in a read on it."""
    try:
        sock.shutdown(socket.SHUT_RDWR)             # wakes a waiting read on Linux
    except OSError:
        pass                                        # already closed
    handle = sock.detach()                          # -1 when the fetch closed it first
    if handle != -1:
        socket.socket(fileno=handle).close()        # wakes it on Windows, where only closing the handle does


_local = threading.local()                          # the watch of the fetch running on this thread


class _Watched:
    """Hands every new socket of a connection to the running fetch's watch (before any TLS handshake)."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        create = self._create_connection

        def watched(*a, **k):
            sock = create(*a, **k)
            _local.watch.adopt(sock)
            return sock
        self._create_connection = watched


class _HTTPConnection(_Watched, http.client.HTTPConnection):
    pass


class _HTTPSConnection(_Watched, http.client.HTTPSConnection):
    pass


class _HTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_HTTPConnection, req)


class _HTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_HTTPSConnection, req, context=self._context)


# No proxy from the environment (HTTP_PROXY): the fetch goes only where the rules above allow.
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _HTTPHandler, _HTTPSHandler, NoRedirects)


def fetch_json(url: str) -> object:
    """The JSON document at url, fetched under the rules above, or Refused."""
    try:
        check_address(url)
    except Refused as refused:
        log.warning("payment request %s refused: %s", shown(url), refused)       # the cause stays in the log
        raise
    watch = _local.watch = _Watch()
    timer = threading.Timer(FETCH_SECONDS, watch.expire)
    timer.daemon = True
    timer.start()
    try:
        body = _exchange(url)
    except Refused:
        if not watch.expired:
            raise
        body = None
    finally:
        timer.cancel()
    if watch.expired:
        log.warning("payment request %s: no answer in %s s", shown(url), FETCH_SECONDS)
        raise Refused(TOO_SLOW)
    try:
        return json.loads(body)
    except ValueError:
        log.warning("payment request %s: body is not valid JSON", shown(url))
        raise Refused(NOT_JSON) from None


def _exchange(url: str) -> bytes:
    """Status, content type, then at most MAX_BYTES of body (rules 3, 5 and 6)."""
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with _opener.open(request, timeout=FETCH_SECONDS) as reply:
            if not reply.headers.get("Content-Type", "").split(";")[0].strip() == "application/json":
                raise Refused(NOT_JSON)
            body = b""
            while chunk := reply.read(4096):
                body += chunk
                if len(body) > MAX_BYTES:
                    raise Refused(TOO_LARGE)
            return body
    except Refused as refused:
        log.warning("payment request %s refused: %s", shown(url), refused)
        raise
    except urllib.error.HTTPError as error:
        log.warning("payment request %s: HTTP %s", shown(url), error.code)
        raise Refused(REDIRECTED if 300 <= error.code < 400 else UNREADABLE) from None
    except TimeoutError:
        log.warning("payment request %s: no answer in %s s", shown(url), FETCH_SECONDS)
        raise Refused(TOO_SLOW) from None
    except (urllib.error.URLError, OSError, http.client.HTTPException) as error:
        if isinstance(getattr(error, "reason", None), TimeoutError):
            log.warning("payment request %s: no answer in %s s", shown(url), FETCH_SECONDS)
            raise Refused(TOO_SLOW) from None
        log.warning("payment request %s: %s", shown(url), error)
        raise Refused(UNREADABLE) from None
