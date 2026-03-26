# claude.md — AI Context for repo-gen-tool

> This file tells Claude Code (and other AI coding assistants) everything they
> need to know about this repository to be immediately useful without asking
> basic questions.

---

## What this project is

`repo-gen` is a web-based tool that generates production-grade data engineering
repositories from Confluence BRDs. It uses Claude (via the Anthropic API) as the
generation engine, a Confluence MCP server to read source documents, and a React UI
for the user interface.

---

## Architecture (one line per layer)

```
Browser (React)  →  FastAPI backend  →  MCP server  →  Confluence Cloud
                                     →  Anthropic API (claude-sonnet-4-6)
                                     →  Host filesystem (output repos)
```

---

## Repo structure

```
backend/
  main.py                  FastAPI: routes, SSE, job state management
  services/
    confluence_mcp.py      Async HTTP client wrapping the MCP server REST bridge
    context_builder.py     Assembles guideline.md + Confluence content → Claude prompt
    claude_client.py       Streaming Anthropic SDK wrapper
    repo_writer.py         State-machine parser → writes FILE blocks to disk
  guidelines/
    pyspark_delta.md       Primary guideline preset (system prompt for Claude)
    dbt_snowflake.md       Alternative preset
frontend/
  src/App.jsx              Entire React UI (single file: Generate / Guideline / History)
docker-compose.yml         Runs frontend + backend + MCP server
README.md                  Full architecture + component docs
```

---

## Key design decisions

| Decision | Detail |
|---|---|
| Job transport | SSE (not WebSockets) — one-directional, proxy-friendly |
| Job store | In-memory dict — replace with Redis for multi-instance prod |
| File parsing | Line-by-line state machine on `### FILE:` headers + code fences |
| Guideline format | Plain Markdown — Claude reads it as system prompt verbatim |
| MCP pattern | Sidecar container — credentials never touch the Python backend |

---

## Files to never change without care

| File | Risk |
|---|---|
| `backend/services/repo_writer.py` | State machine is load-bearing; regex changes break all parsing |
| `backend/guidelines/pyspark_delta.md` | System prompt — every change affects all future generations |
| `backend/services/claude_client.py` | Model name + token limit affect cost and output quality |
| `docker-compose.yml` | Volume mount for output directory affects where repos land |

---

## Common tasks

**Add a new guideline preset:**
Create `backend/guidelines/<name>.md`. No code changes. Backend auto-discovers on restart.

**Change the Claude model:**
Edit `GENERATION_MODEL` in `backend/services/claude_client.py`.

**Add a new API endpoint:**
Add route to `backend/main.py`. Follow the existing pattern (Pydantic models, logging, background tasks).

**Add a new UI page:**
Add a component function in `frontend/src/App.jsx` and a nav item in the sidebar array.

**Run backend only (no Docker):**
```bash
cd backend && uvicorn main:app --reload --port 8000
```

---

## Environment variables (required)

```
ANTHROPIC_API_KEY       sk-ant-...
MCP_SERVER_URL          http://localhost:3000
CONFLUENCE_BASE_URL     https://your-org.atlassian.net/wiki
CONFLUENCE_USERNAME     your@email.com
CONFLUENCE_API_TOKEN    your-atlassian-token
```

See `backend/.env.example` for the full list with defaults.
