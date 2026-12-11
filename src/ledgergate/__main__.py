"""`python -m ledgergate`: start the server with readiness and a drain on SIGTERM (Section 10.3)."""

from ledgergate.lifecycle import run

if __name__ == "__main__":
    run()
