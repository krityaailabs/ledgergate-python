# Section 8.4: base images pinned by digest as well as tag. A tag can be moved to other contents; a digest
# cannot. The tag stays for people to read; Docker uses the digest.
# Section 9.3: the test stage. `docker build --target test .` runs the style check and the unit tests inside the
# same pinned image the server runs on, so a laptop and the hosted runner test with the same Python and packages.
# The lab worksheet checks (tests/test_labs.py) are left out: they check your answers, not LedgerGate.
FROM python:3.13.18-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS test

COPY --from=ghcr.io/astral-sh/uv:0.13.12@sha256:9a080616fc96583cc7014041433121eec66b0e00d255a25b4d9ba81397716fbb /uv /usr/local/bin/uv

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project

COPY . .
ARG TESTS="tests --ignore=tests/test_labs.py"
# LINT=false is for the mutants stage only: a mutant must be caught by a test, not by the style check.
ARG LINT=true
RUN { [ "$LINT" != true ] || uv run --frozen ruff check; } && uv run --frozen pytest -q -p no:cacheprovider $TESTS

# Section 10.1: the build stage. uv installs the locked packages and LedgerGate itself (not as an editable link)
# into /app/.venv. Only that folder goes into the image that runs: no uv, no pyproject, no tests.
FROM python:3.13.18-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS build

COPY --from=ghcr.io/astral-sh/uv:0.13.12@sha256:9a080616fc96583cc7014041433121eec66b0e00d255a25b4d9ba81397716fbb /uv /usr/local/bin/uv

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src ./src
RUN uv sync --frozen --no-dev --no-editable

# The image that runs. Built after the test stage only when that stage is asked for (--target test); a plain
# build skips it. Same pinned base as the build stage, so the virtual environment's Python is the same one.
FROM python:3.13.18-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7

LABEL org.opencontainers.image.title="ledgergate" org.opencontainers.image.version="0.1.0"

RUN useradd --create-home ledgergate
# Section 12.3: the audit log's folder, owned by the server's user (a new volume copies this ownership).
RUN mkdir -p /var/lib/ledgergate/audit && chown ledgergate /var/lib/ledgergate/audit
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
USER ledgergate

# Settings and secrets come from outside the image (Section 10.2). PORT is set by Cloud Run; 8080 elsewhere.
EXPOSE 8080
# Section 10.3: python -m ledgergate adds readiness and a drain on SIGTERM around uvicorn.
CMD ["/app/.venv/bin/python", "-m", "ledgergate"]
