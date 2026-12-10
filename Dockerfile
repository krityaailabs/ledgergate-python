# Section 8.4: base images pinned by digest as well as tag. A tag can be moved to other contents; a digest
# cannot. The tag stays for people to read; Docker uses the digest.
FROM python:3.13.18-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7

COPY --from=ghcr.io/astral-sh/uv:0.13.12@sha256:9a080616fc96583cc7014041433121eec66b0e00d255a25b4d9ba81397716fbb /uv /usr/local/bin/uv

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src ./src
RUN uv sync --frozen --no-dev

RUN useradd --create-home ledgergate
USER ledgergate

EXPOSE 8080
CMD ["/app/.venv/bin/uvicorn", "ledgergate.server:app", "--host", "0.0.0.0", "--port", "8080"]
