FROM python:3.13.18-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.12 /uv /usr/local/bin/uv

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
