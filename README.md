# LedgerGate (Python track)

The MCP server of a fictional retail bank, built with the official MCP Python SDK. Lab code for the course "Production MCP Servers: OAuth, Deployment & Observability". Protocol baseline: MCP specification revision 2026-07-28.

## Run it

You need Docker. For the local commands you also need Python 3.13 and uv.

```
cp .env.example .env
docker compose up -d --build
curl http://localhost:8080/healthz
```

| Service | Address |
|---|---|
| LedgerGate MCP endpoint | http://localhost:8080/mcp |
| LedgerGate health | http://localhost:8080/healthz |
| Keycloak | http://localhost:8180 |
| MCP Inspector | http://localhost:6274 (the full address with its token is in `docker compose logs inspector`) |

Stop everything with `docker compose down`.

## Local commands

```
uv sync
uv run pytest tests/test_server.py
uv run pytest tests/test_labs.py -k s01
uv run uvicorn ledgergate.server:app --port 8080
```

Stop the `ledgergate` container first if you run the server locally; both use port 8080.

## Branches and tags

A fresh clone is on `main`, which is the Section 0 start state. The finished states are on tags.

| Tag | State |
|---|---|
| `s00-start` (same as `main`) | Section 0 lab not done: `labs/s00/answers.json` is empty, so the lab check fails |
| `s00` | Section 0 lab done |
| `s01-start` | Section 1 lab not done: `labs/s01/answers.json` is empty |
| `s01` | Section 1 lab done |

From Section 1 on, start each lab on your own branch: `git switch -c my-s01 s01-start`. A finish tag holds a filled-in worksheet. It is the answer key, so open it after you have tried.

## Settings

`.env` holds the ports and two local-only test values. If port 8080 is taken on your machine, change `LEDGERGATE_PORT` in `.env` and use that port in every command.

## What is here in Sections 0 and 1

A small preview server with two tools that touch no customer data: `get_branch_hours` and `book_branch_appointment`. You do not write server code yet. In Section 1 you talk to this server with curl and read every header. You build the real LedgerGate tools from Section 2.

All data is synthetic. LedgerGate is not a real bank.
