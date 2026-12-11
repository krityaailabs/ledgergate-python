"""Section 10.3: readiness, and a shutdown that drops no call.

Liveness (/healthz) says the process answers. Readiness (/readyz) says "send me new work". They differ during
shutdown: the process still answers, but it wants no new work.

On SIGTERM (what `docker stop`, Kubernetes and both clouds send first):
  1. readiness turns to 503 at once, so the platform stops routing new calls here;
  2. for LEDGERGATE_DRAIN_SECONDS (default 3) the server keeps serving whatever still arrives,
     because the platform takes a moment to notice;
  3. then it stops accepting connections and gives calls in flight LEDGERGATE_SHUTDOWN_TIMEOUT_SECONDS
     (default 5) to finish, and exits.
3 + 5 = 8 seconds fits inside the shortest grace period we deploy to (Cloud Run: 10 s before SIGKILL).
The same numbers on both tracks.

Readiness does not ask Keycloak: if it did, a Keycloak blip would take every copy out at once.
"""

import logging
import os
import threading

import uvicorn

log = logging.getLogger("ledgergate.lifecycle")

DRAIN_SECONDS = float(os.environ.get("LEDGERGATE_DRAIN_SECONDS", "3"))
SHUTDOWN_TIMEOUT_SECONDS = int(os.environ.get("LEDGERGATE_SHUTDOWN_TIMEOUT_SECONDS", "5"))

_draining = threading.Event()


def ready() -> bool:
    return not _draining.is_set()


def start_draining() -> None:
    _draining.set()


class DrainingServer(uvicorn.Server):
    """uvicorn's server, with a drain before its own graceful shutdown. A second signal stops at once."""

    def handle_exit(self, sig, frame) -> None:
        if _draining.is_set():
            super().handle_exit(sig, frame)
            return
        start_draining()
        log.warning("shutdown requested: readiness is now 503; draining for %ss", DRAIN_SECONDS)

        def stop() -> None:
            log.warning("drain over: no new connections; up to %ss for calls in flight", SHUTDOWN_TIMEOUT_SECONDS)
            super(DrainingServer, self).handle_exit(sig, frame)

        timer = threading.Timer(DRAIN_SECONDS, stop)
        timer.daemon = True
        timer.start()


def run() -> None:
    port = int(os.environ.get("PORT", "8080"))       # Cloud Run sets PORT; 8080 everywhere else
    config = uvicorn.Config("ledgergate.server:app", host="0.0.0.0", port=port,
                            timeout_graceful_shutdown=SHUTDOWN_TIMEOUT_SECONDS)
    DrainingServer(config).run()
