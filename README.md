# repo-gen — AI-Powered Data Engineering Repo Generator

> **Give it a Confluence doc. Get a production-grade data engineering repo.**
>
> `repo-gen` reads your Business Requirement Documents from Confluence,
> combines them with your organisation's coding standards (`guideline.md`),
> and calls Claude to generate a complete, commented, tested repository —
> ready to run on day one.

---

## Table of Contents

1. [What it does](#1-what-it-does)
2. [Architecture overview](#2-architecture-overview)
3. [Component definitions](#3-component-definitions)
   - 3.1 [Web UI (Frontend)](#31-web-ui-frontend)
   - 3.2 [FastAPI Backend](#32-fastapi-backend)
   - 3.3 [Confluence MCP Server](#33-confluence-mcp-server)
   - 3.4 [Context Builder](#34-context-builder)
   - 3.5 [Claude Client](#35-claude-client)
   - 3.6 [Repo Writer](#36-repo-writer)
   - 3.7 [guideline.md](#37-guidelinemd)
4. [Data flow — step by step](#4-data-flow--step-by-step)
5. [What gets generated](#5-what-gets-generated)
6. [Project structure](#6-project-structure)
7. [Quick start (Docker)](#7-quick-start-docker)
8. [Local development setup](#8-local-development-setup)
9. [Configuration reference](#9-configuration-reference)
10. [Writing and customising guideline.md](#10-writing-and-customising-guidelinemd)
11. [Adding a new guideline preset](#11-adding-a-new-guideline-preset)
12. [API reference](#12-api-reference)
13. [Troubleshooting](#13-troubleshooting)
14. [Design decisions & trade-offs](#14-design-decisions--trade-offs)

---

## 1. What it does

Most data engineering teams write the same boilerplate repeatedly: Bronze/Silver/Gold
layer DDL, PySpark ingestion jobs, SCD Type 2 merge logic, DQ check functions, pytest
fixtures, config YAML files, README, architecture docs. The only thing that changes
between projects is the business domain — the structure stays the same.

`repo-gen` automates that structure. You write (or already have) a Business Requirement
Document in Confluence. You paste the URL. The tool fetches it, extracts the schema,
transformation rules, DQ requirements, and SLA targets, then instructs Claude to produce
a full repository that matches your team's exact conventions — as defined in `guideline.md`.

**What you get in ~2 minutes:**
- All PySpark jobs with docstrings, type hints, and logging
- SQL DDL for every layer with column comments
- SCD Type 2 merge logic (two-step expire + insert)
- DQ check functions with a quarantine pattern
- pytest unit tests covering all DQ rules and SCD2 scenarios
- YAML config files for dev and prod environments
- Architecture docs, assumptions log, source-to-target mapping
- `claude.md` so any AI coding tool understands your repo immediately

---

## 2. Architecture overview

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                            USER'S BROWSER                                   │
│                                                                             │
│   ┌─────────────────────────────────────────────────────────────────────┐   │
│   │                    React Web UI  (port 5173)                        │   │
│   │                                                                     │   │
│   │   [Confluence URLs]  [Guideline preset]  [Overrides]  [Output dir] │   │
│   │                             │                                       │   │
│   │              POST /api/generate ──────────────────────────────┐    │   │
│   │              GET  /api/generate/{id}/stream  (SSE) ◄──────────┘    │   │
│   └─────────────────────────────────────────────────────────────────────┘   │
└───────────────────────────────────────┬─────────────────────────────────────┘
                                        │ HTTP / SSE
┌───────────────────────────────────────▼─────────────────────────────────────┐
│                       FastAPI Backend  (port 8000)                          │
│                                                                             │
│  ┌──────────────┐   ┌─────────────────┐   ┌──────────────┐   ┌──────────┐  │
│  │  Confluence  │   │ Context Builder │   │    Claude    │   │  Repo    │  │
│  │  MCP Client  │──▶│                 │──▶│    Client    │──▶│  Writer  │  │
│  │              │   │  guideline.md   │   │  (API call)  │   │          │  │
│  └──────┬───────┘   │  + page content │   └──────────────┘   └────┬─────┘  │
│         │           └─────────────────┘                           │        │
└─────────┼───────────────────────────────────────────────────────── ┼────────┘
          │ HTTP                                                      │ write
          ▼                                                           ▼
┌─────────────────────┐                                   ┌─────────────────────┐
│  Confluence MCP     │                                   │   Output directory  │
│  Server (port 3000) │                                   │   (host filesystem) │
│                     │                                   │                     │
│  Reads pages via    │                                   │  my_pipeline/       │
│  Atlassian REST API │                                   │  ├── pipelines/     │
└──────────┬──────────┘                                   │  ├── sql/           │
           │ Atlassian REST API                           │  ├── tests/         │
           ▼                                              │  └── ...            │
┌─────────────────────┐                                   └─────────────────────┘
│  Confluence Cloud   │
│  (your org's BRDs)  │
└─────────────────────┘
```

### Request lifecycle

```
User clicks "Generate"
        │
        ▼
POST /api/generate          ← returns job_id immediately (202 Accepted)
        │
        ├── Background task starts
        │           │
        │           ▼
        │   1. MCP client fetches Confluence pages (parallel, async)
        │           │
        │           ▼
        │   2. Context builder merges guideline.md + page content into prompt
        │           │
        │           ▼
        │   3. Claude API called (streaming) → text deltas pushed to SSE queue
        │           │
        │           ▼
        │   4. Repo writer parses FILE blocks from Claude's response
        │           │
        │           ▼
        │   5. Files written to output_dir on host filesystem
        │
        ▼
GET /api/generate/{id}/stream   ← frontend connects here, receives SSE events
        │
        └── Events: status | delta | warning | done | error
```

---

## 3. Component definitions

### 3.1 Web UI (Frontend)

**Location**: `frontend/`
**Technology**: React 18 + Vite
**Port**: 5173 (dev), 80 (Docker/nginx)

The browser-based interface that data engineers interact with. It has three pages:

| Page | Purpose |
|---|---|
| **Generate repo** | Main form: paste URLs, pick guideline, set overrides, kick off generation |
| **guideline.md** | View and switch between available guideline presets |
| **History** | Session history of previously generated repos |

The frontend connects to the backend over two mechanisms:
- **REST** (`POST /api/generate`) to submit jobs
- **Server-Sent Events** (`GET /api/generate/{id}/stream`) to receive live progress

SSE is used (instead of WebSockets) because the data flow is strictly
one-directional: server → browser. SSE is simpler, works through proxies
and load balancers without special configuration, and reconnects automatically
if the connection drops.

The MCP status indicator in the sidebar pings `GET /api/health` on load to
confirm the Confluence MCP server is reachable before the user submits a job.

---

### 3.2 FastAPI Backend

**Location**: `backend/main.py`
**Technology**: Python 3.11, FastAPI, uvicorn
**Port**: 8000

The backend is the orchestration layer. It receives job submissions, coordinates
all four services (MCP client, context builder, Claude client, repo writer), and
streams progress back to the frontend.

**Job lifecycle management:**

Each submission gets a UUID job ID. Jobs are tracked in an in-memory dictionary
(`_jobs: dict[str, Job]`). Each `Job` object holds:
- The original request parameters
- Current status (pending → fetching → building → generating → writing → done/failed)
- An `asyncio.Queue` of SSE events
- A replay log of all past events (so late-connecting browsers get full history)

Jobs are processed as FastAPI `BackgroundTasks` — the endpoint returns
immediately with a `202 Accepted` and the job runs asynchronously. The frontend
connects to the SSE stream URL returned in the response.

> **Production note**: The in-memory job store is intentionally simple. For
> production use with multiple backend instances, replace `_jobs` with Redis
> (using `aioredis`) or a PostgreSQL `jobs` table. The `Job.stream()` method
> would then read from a Redis pub/sub channel or a DB polling loop.

---

### 3.3 Confluence MCP Server

**Location**: `backend/services/confluence_mcp.py` (client code)
**External service**: [mcp-atlassian](https://github.com/sooperset/mcp-atlassian)
**Port**: 3000

MCP (Model Context Protocol) is Anthropic's open standard for connecting AI
models to external data sources via a standardised tool-calling interface.
The `mcp-atlassian` server implements this protocol for Atlassian products
(Confluence and Jira).

**What the MCP server does:**
1. Receives a Confluence page URL
2. Authenticates to the Atlassian REST API using your credentials
3. Fetches the page in Confluence storage format (a form of XML)
4. Converts it to clean plain text (strips markup, tables become text, macros are expanded)
5. Returns structured page metadata (title, space key, last modified date)

**What `confluence_mcp.py` does:**
- Wraps the MCP server's REST bridge with an async HTTP client (`httpx`)
- Fetches multiple pages concurrently using `asyncio.gather()`
- Handles partial failures gracefully: a single failing page is logged and
  skipped rather than aborting the entire job
- Exposes a `health_check()` method used by `GET /api/health`

**Authentication flow:**
```
Your .env file
  CONFLUENCE_USERNAME + CONFLUENCE_API_TOKEN
          │
          ▼
docker-compose.yml injects these into the MCP server container as env vars
          │
          ▼
MCP server authenticates to Atlassian REST API on your behalf
          │
          ▼
Backend only ever calls the MCP server — it never touches Atlassian credentials directly
```

This separation means your Atlassian credentials never travel through the Python backend
or get logged anywhere in the application.

---

### 3.4 Context Builder

**Location**: `backend/services/context_builder.py`

The context builder assembles the two-part prompt that gets sent to Claude:

**Part 1 — System prompt** (the `guideline.md` content):
- Tells Claude *how* to build repos: folder structure, coding standards,
  layer rules, DQ patterns, naming conventions
- This is fixed per guideline preset — the same for every job using that preset
- Becomes Claude's "personality" and "constitution" for repo generation

**Part 2 — User message** (assembled at runtime):
- A preamble instructing Claude to act as a senior data engineer
- All fetched Confluence page contents, clearly labelled with title, URL, space, and date
- Any per-run override values (SQL dialect, architecture, etc.)
- Explicit output format instructions: every file must be wrapped in a
  `### FILE: path/to/file.ext` block followed by a code fence

The separation of system prompt vs user message is important: it matches how
Claude's context window is partitioned. The system prompt is cached by the
Anthropic API (reducing cost on repeated runs with the same guideline), while
the user message contains the variable content.

**Token budgeting:**
The builder includes a rough token estimator (length ÷ 4) to warn if the
assembled prompt is likely to exceed the model's context window. For very
long Confluence documents, consider splitting across multiple jobs or
summarising the source pages first.

---

### 3.5 Claude Client

**Location**: `backend/services/claude_client.py`
**Model**: `claude-sonnet-4-6`
**Max output tokens**: 16,000

The Claude client wraps the `anthropic.AsyncAnthropic` SDK and exposes a
single async generator method: `generate_repo_stream()`.

**Why streaming matters here:**
Repo generation takes 60–120 seconds for a typical 20-file output. Without
streaming, the frontend shows a blank spinner for the entire duration. With
streaming, the backend:
1. Opens a streaming connection to the Anthropic API
2. Receives text deltas as Claude writes each line
3. Immediately pushes each delta into the job's SSE event queue
4. The frontend receives and can display live progress

**Error handling:**
The client catches Anthropic SDK errors (`RateLimitError`, `AuthenticationError`,
`APIError`) and yields human-readable error messages into the stream rather
than crashing the background task. The frontend displays these as error states.

**Model choice:**
`claude-sonnet-4-6` is used by default — it produces high-quality code and
documentation at a good speed/cost ratio. Switch to `claude-opus-4-6` in
`claude_client.py` if you need to generate very large repos (30+ files) or
if the default model omits files for complex BRDs.

---

### 3.6 Repo Writer

**Location**: `backend/services/repo_writer.py`

The repo writer parses Claude's response and writes files to disk. Claude is
instructed to wrap every generated file in this exact format:

```
### FILE: pipelines/ingestion_job.py
```python
<file content here>
```
```

The writer uses a **line-by-line state machine** with three states:

```
SCANNING   ──(finds "### FILE: ...")──▶  IN_HEADER
IN_HEADER  ──(finds opening ```)──────▶  IN_FILE
IN_FILE    ──(finds closing ```)──────▶  SCANNING  (writes file, resets state)
```

**Why a state machine instead of regex?**
The FILE blocks can be hundreds of lines long. A regex approach would require
buffering Claude's entire response before parsing — defeating the purpose of
streaming. The state machine works line-by-line on the buffer as it fills,
enabling incremental progress reporting ("writing file 8 of 21...").

**Security:**
The writer sanitises relative paths to prevent path traversal attacks
(`../../etc/passwd` style). Any path that resolves outside the output directory
is blocked and logged. Files are written atomically using a write-then-rename
pattern (`.tmp` intermediate) to prevent partial files if the process is
interrupted.

**Manifest:**
After writing all files, the writer produces a `MANIFEST.txt` in the output
directory listing every file path and size. This is useful for CI verification
and auditing what was generated.

---

### 3.7 guideline.md

**Location**: `backend/guidelines/pyspark_delta.md`, `backend/guidelines/dbt_snowflake.md`

`guideline.md` is the most important file in the entire tool. It is the
**system prompt** sent to Claude for every repo generation run. It defines:

| Section | What it controls |
|---|---|
| Mandatory files | The complete list of files Claude must always generate |
| Folder structure | Exact directory layout with path names |
| Tech stack defaults | PySpark version, Delta version, test framework, config format |
| Coding standards | PEP8, type hints, docstrings, logging rules, constant naming |
| SQL style | Keyword casing, parameterisation, commenting |
| Layer-specific rules | What Bronze/Silver/Gold each must and must not do |
| DQ rules | Which 5 checks to always implement and what each returns |
| Ambiguity protocol | How Claude must handle missing/unclear BRD information |
| Naming conventions | Table, column, function, file naming patterns |
| claude.md spec | What the AI context file in the generated repo must contain |

Think of `guideline.md` as your organisation's **data engineering style guide**
expressed in natural language. It encodes decisions your team has already made
(SCD Type 2, soft deletes, MD5 hashing, quarantine pattern, etc.) so Claude
applies them consistently without needing to be told each time.

**Updating guideline.md updates every future repo generation run.** There is
no code to change — just edit the markdown file.

---

## 4. Data flow — step by step

```
Step 1 — FORM SUBMISSION
  User fills in: Confluence URLs, guideline preset, overrides, output directory
  Frontend sends: POST /api/generate { urls, guideline, overrides, output_dir }
  Backend returns: { job_id, stream_url } immediately (job runs in background)

Step 2 — SSE CONNECTION
  Frontend connects to GET /api/generate/{job_id}/stream
  This is a long-lived HTTP connection; the server pushes events as they happen

Step 3 — CONFLUENCE FETCH (MCP)
  Backend calls ConfluenceMCPClient.fetch_pages(urls)
  For each URL (in parallel):
    → POST http://mcp-server:3000/invoke { tool: "confluence_get_page", url }
    ← { title, space_key, content (plain text), page_id, last_modified }
  SSE event pushed: { type: "status", step: "fetching", message: "Fetched 2 pages" }

Step 4 — PROMPT ASSEMBLY (Context Builder)
  System prompt = guideline.md file contents (verbatim)
  User message  = preamble + page 1 content + page 2 content + overrides + output format rules
  Token estimate computed and logged

Step 5 — CLAUDE GENERATION (Streaming)
  POST https://api.anthropic.com/v1/messages (streaming)
  Body: { model, system: guideline, messages: [{ role: user, content: assembled_context }] }
  Claude streams back text deltas:
    "### FILE: pipelines/ingestion_job.py\n```python\n..."
    "\"\"\"...\"\"\"\nimport ...\n"
    ... (continues for 60-120 seconds)
  Each delta pushed to SSE queue: { type: "delta", text: "..." }
  Frontend can optionally display live output

Step 6 — FILE PARSING (Repo Writer state machine)
  Full response buffered as it streams
  State machine scans for ### FILE: headers → opening fences → content → closing fences
  Each complete file block written to output_dir atomically

Step 7 — COMPLETION
  MANIFEST.txt written to output directory
  SSE event pushed: { type: "done", file_count: 21, files: [...] }
  Frontend shows file tree and "Generate another" button
```

---

## 5. What gets generated

For a PySpark + Delta Lake project (default preset), every run produces:

```
<project_name>/
├── README.md                          Overview, architecture, quick start
├── claude.md                          AI context for Claude Code / Copilot
├── .gitignore                         Python, Spark, Delta, IDE, secrets
├── requirements.txt                   Pinned dependencies
├── MANIFEST.txt                       List of all generated files + sizes
│
├── config/
│   ├── dev.yaml                       Spark local mode, low shuffle partitions
│   └── prod.yaml                      YARN/cluster mode, cloud storage paths
│
├── docs/
│   ├── architecture.md                Layer design, data flow, change detection
│   ├── assumptions.md                 Numbered assumptions + open questions
│   └── source_to_target_mapping.md    Field-level mapping for every layer
│
├── pipelines/
│   ├── ingestion_job.py               Bronze: extract + raw load
│   ├── silver_transformation_job.py   Silver: DQ gate + transformations
│   ├── gold_scd2_job.py               Gold: SCD Type 2 expire + insert
│   └── data_quality_job.py            Standalone DQ report job
│
├── sql/
│   ├── ddl/
│   │   ├── create_bronze_tables.sql   Bronze + quarantine DDL
│   │   ├── create_silver_tables.sql   Silver DDL
│   │   └── create_gold_tables.sql     Gold SCD2 DDL with CDC
│   └── transformations/
│       ├── bronze_to_silver.sql       SQL equivalent of Silver transforms
│       └── silver_to_gold.sql         Two-step SCD2 MERGE statements
│
├── tests/
│   ├── test_dq_checks.py              Unit tests for all 5 DQ rules
│   └── test_scd2_logic.py             SCD2: new, changed, unchanged, deleted
│
└── utils/
    ├── schema_definitions.py          Centralised StructType schemas
    └── dq_checks.py                   5 DQ check functions + composite runner
```

**Every Python file includes:**
- Module-level docstring: purpose, pipeline position, CLI usage
- Type hints on all function signatures
- Docstrings with Args, Returns, Raises
- `logging` (never `print()`)
- Inline comments on non-obvious logic

**Every SQL file includes:**
- Header block explaining purpose and usage
- UPPERCASE keywords
- One column per line in SELECT
- Parameterised with `CAST(':run_date' AS DATE)`
- Comments on non-obvious WHERE clauses

---

## 6. Project structure

```
repo-gen-tool/
├── backend/
│   ├── main.py                        FastAPI app: routes, job management, SSE
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── .env.example                   Copy to .env and fill in credentials
│   ├── guidelines/
│   │   ├── pyspark_delta.md           Default guideline (PySpark + Delta Lake)
│   │   └── dbt_snowflake.md           Alternative preset (dbt + Snowflake)
│   └── services/
│       ├── confluence_mcp.py          MCP client: fetches Confluence pages
│       ├── context_builder.py         Assembles guideline + pages into Claude prompt
│       ├── claude_client.py           Anthropic API wrapper with streaming
│       └── repo_writer.py             Parses FILE blocks, writes files to disk
│
├── frontend/
│   ├── src/
│   │   ├── main.jsx                   React entry point
│   │   └── App.jsx                    Full UI: Generate / Guideline / History pages
│   ├── index.html
│   ├── package.json
│   ├── vite.config.js
│   ├── Dockerfile
│   └── nginx.conf                     SSE-friendly nginx config (buffering disabled)
│
├── docker-compose.yml                 Runs frontend + backend + MCP server together
└── README.md                          This file
```

---

## 7. Quick start (Docker)

**Prerequisites**: Docker Desktop (or Docker Engine + Compose plugin)

```bash
# 1. Clone the repo
git clone https://github.com/your-org/repo-gen-tool.git
cd repo-gen-tool

# 2. Set up environment
cp backend/.env.example backend/.env
# Edit backend/.env — fill in:
#   ANTHROPIC_API_KEY=sk-ant-...
#   CONFLUENCE_BASE_URL=https://your-org.atlassian.net/wiki
#   CONFLUENCE_USERNAME=your@email.com
#   CONFLUENCE_API_TOKEN=your-atlassian-token

# 3. Start all services
docker-compose up --build

# 4. Open the UI
# http://localhost:5173
```

**Getting an Atlassian API token:**
1. Go to https://id.atlassian.com/manage-profile/security/api-tokens
2. Click "Create API token"
3. Copy the token into `CONFLUENCE_API_TOKEN` in your `.env`

---

## 8. Local development setup

Run services individually for faster iteration:

```bash
# ── Terminal 1: MCP server ────────────────────────────────────────────────────
docker run -p 3000:3000 \
  -e CONFLUENCE_URL=https://your-org.atlassian.net/wiki \
  -e CONFLUENCE_USERNAME=your@email.com \
  -e CONFLUENCE_API_TOKEN=your-token \
  -e MCP_TRANSPORT=http \
  ghcr.io/sooperset/mcp-atlassian:latest

# ── Terminal 2: Backend ───────────────────────────────────────────────────────
cd backend
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env       # fill in your keys
uvicorn main:app --reload --port 8000

# ── Terminal 3: Frontend ──────────────────────────────────────────────────────
cd frontend
npm install
npm run dev                 # http://localhost:5173
```

### Running backend tests

```bash
cd backend
pytest -v
```

---

## 9. Configuration reference

### backend/.env

| Variable | Required | Description |
|---|---|---|
| `ANTHROPIC_API_KEY` | Yes | Your Anthropic API key. Get it from console.anthropic.com |
| `MCP_SERVER_URL` | Yes | URL of the MCP server. Default: `http://localhost:3000` |
| `CONFLUENCE_BASE_URL` | Yes | Your Confluence Cloud base URL, e.g. `https://org.atlassian.net/wiki` |
| `CONFLUENCE_USERNAME` | Yes | Your Atlassian account email |
| `CONFLUENCE_API_TOKEN` | Yes | Atlassian API token (not your password) |
| `CORS_ORIGINS` | No | Comma-separated allowed frontend origins. Default: `http://localhost:5173` |
| `MCP_REQUEST_TIMEOUT_S` | No | Timeout per Confluence page fetch (seconds). Default: `30` |
| `CUSTOM_GUIDELINE_PATH` | No | Absolute path to a custom guideline.md for `guideline=custom` jobs |

### Per-job overrides (UI or API)

| Override key | Default | Options |
|---|---|---|
| `architecture` | `Medallion (Bronze/Silver/Gold)` | `Lambda`, `Kappa` |
| `sql_dialect` | `Spark SQL` | `Snowflake`, `BigQuery`, `PostgreSQL` |
| `test_framework` | `pytest` | `unittest`, `great_expectations` |
| `change_detection` | `MD5 hash` | `Timestamp-based`, `Full diff` |

Overrides are injected into the user message with higher priority than guideline defaults.
Claude's instruction is explicit: "overrides take precedence over guideline defaults."

---

## 10. Writing and customising guideline.md

`guideline.md` is the soul of the tool. Every team should maintain their own version
that encodes their actual standards. Here is what each section should contain:

### Mandatory files section
List every file Claude must always generate, with the exact relative path.
Be explicit — if it's not listed, Claude may omit it for short BRDs.

```markdown
## Mandatory files — always generate ALL of these
- `README.md`
- `claude.md`
- `pipelines/ingestion_job.py`
... (list every file)
```

### Folder structure section
Show the exact directory tree. Claude uses this to name and place files correctly.
Do not use approximate names like "jobs/" if you mean "pipelines/".

### Tech stack defaults section
Be specific about versions. "PySpark" is not enough — "PySpark 3.5 + Delta Lake 3.x" is.
Include config format, test framework, linter, and type checker.

### Coding standards section
The more specific, the more consistent the output:
- ✅ "Use `withColumns({...})` over chained `withColumn()` calls."
- ✅ "Use `logging.getLogger(__name__)` — never `print()`."
- ❌ "Follow best practices." (too vague)

### Layer-specific rules section
Define what each layer is and is not allowed to do:
- Bronze: no transformations, partition by date, append-only
- Silver: transformations applied, DQ gate, hash computed
- Gold: SCD Type 2 only, soft deletes, no partition

### Ambiguity protocol section
Always include instructions for what Claude should do when the BRD is unclear.
Without this, Claude invents rules — which is exactly what you don't want.

```markdown
## Handling ambiguity
If the source document does not specify something:
- Document the assumption in docs/assumptions.md (format: A1, A2, ...)
- Document the open question (format: OQ1, OQ2, ...)
- Never invent business rules not stated in the source document
```

---

## 11. Adding a new guideline preset

1. Create `backend/guidelines/your_preset_name.md` following the structure above.
2. The preset name becomes the value passed as `guideline` in the API request.
3. Restart the backend — it discovers presets by scanning the `guidelines/` directory.
4. The new preset appears in `GET /api/guidelines` and in the frontend's preset selector.

No code changes required.

---

## 12. API reference

### POST /api/generate

Submit a new repo generation job.

**Request body:**
```json
{
  "urls": ["https://org.atlassian.net/wiki/spaces/DE/pages/123/My+BRD"],
  "guideline": "pyspark_delta",
  "output_dir": "~/projects/my_pipeline",
  "overrides": {
    "sql_dialect": "Snowflake",
    "architecture": "Medallion (Bronze/Silver/Gold)"
  }
}
```

**Response (202 Accepted):**
```json
{
  "job_id": "a1b2c3d4-...",
  "status": "pending",
  "stream_url": "/api/generate/a1b2c3d4-.../stream"
}
```

---

### GET /api/generate/{job_id}/stream

SSE stream of job progress events. Connect immediately after POST.

**Event types:**

```
data: {"type": "status", "step": "fetching", "message": "Fetching 2 Confluence pages..."}

data: {"type": "status", "step": "generating", "message": "Claude is generating files..."}

data: {"type": "delta", "text": "### FILE: pipelines/ingestion_job.py\n```python\n..."}

data: {"type": "warning", "message": "Could not write utils/dq_checks.py: permission denied"}

data: {"type": "done", "file_count": 21, "output_dir": "/home/user/projects/my_pipeline",
       "files": [{"path": "README.md", "size": 4210}, ...]}

data: {"type": "error", "message": "All Confluence pages failed to fetch. Check MCP connectivity."}
```

**Steps** (in order): `fetching` → `building` → `generating` → `writing`

---

### GET /api/jobs

Returns all jobs in reverse chronological order.

### GET /api/jobs/{job_id}

Returns full details for one job including the original request parameters.

### GET /api/guidelines

Returns available guideline presets:
```json
[
  {"name": "pyspark_delta", "description": "PySpark + Delta Lake guideline", "size_chars": 4821},
  {"name": "dbt_snowflake", "description": "dbt + Snowflake guideline", "size_chars": 2103}
]
```

### GET /api/health

```json
{
  "status": "ok",
  "mcp_connected": true,
  "anthropic_key_set": true
}
```

---

## 13. Troubleshooting

### MCP server shows "Not connected" in the sidebar

1. Confirm the MCP container is running: `docker ps | grep mcp`
2. Check MCP logs: `docker logs repo-gen-mcp`
3. Verify `CONFLUENCE_URL`, `CONFLUENCE_USERNAME`, `CONFLUENCE_API_TOKEN` in `.env`
4. Test manually: `curl http://localhost:3000/health`

### "All Confluence pages failed to fetch"

- Check the Confluence page is publicly readable or your API token has access
- Verify the URL is the full browser URL (not a shortened share link)
- Check `MCP_REQUEST_TIMEOUT_S` — large pages may need a higher value (e.g. `60`)

### Generated repo is missing files

- The BRD may be very long, pushing Claude's output close to `MAX_OUTPUT_TOKENS`
- Increase `MAX_OUTPUT_TOKENS` in `claude_client.py` (default 16000 → 32000)
- Or split the BRD across multiple Confluence pages and pass all URLs

### Output files have wrong paths

- Check `output_dir` in the request — tilde expansion is supported (`~/projects/...`)
- The backend container needs write access to the mounted output directory
- In docker-compose, the volume mount maps `OUTPUT_BASE_DIR` on the host to `/output` in the container

### Claude is inventing business rules not in the BRD

- Tighten the ambiguity protocol section of your `guideline.md`
- Add: "Never invent column names, table names, or transformation logic not explicitly stated."
- Consider adding example assumptions to show Claude the expected format

---

## 14. Design decisions & trade-offs

| Decision | Choice | Reason | Trade-off |
|---|---|---|---|
| API vs Claude Code | Anthropic Python SDK | Programmatic, automatable, no TTY required | No interactive editing mid-generation |
| Streaming transport | SSE (not WebSockets) | One-directional, simpler, proxy-friendly, auto-reconnect | Cannot send data back from browser |
| Job store | In-memory dict | Zero dependencies, simple, fast | Lost on restart; not multi-instance safe |
| File format parsing | State machine (not regex) | Works incrementally during streaming | More code than a regex; relies on Claude following format |
| Guideline format | Markdown (not JSON/YAML) | Human-editable, Claude reads it naturally | No schema validation |
| MCP for Confluence | Separate sidecar service | Credentials never touch backend, reusable across tools | Extra container to manage |
| Model | claude-sonnet-4-6 | Best speed/quality/cost for code generation | For very complex BRDs, claude-opus-4-6 may produce better output |
| Output atomic writes | Write-then-rename | Prevents partial files on crash | Requires temp file space equal to each file |

---

## Contributing

1. Fork the repo
2. Edit `backend/guidelines/pyspark_delta.md` to match your team's standards
3. Add a new preset in `backend/guidelines/` for any new tech stack
4. Submit a PR — guideline improvements benefit everyone

The most impactful contributions are better `guideline.md` presets. Code changes are welcome too.

---

## Licence

MIT. See `LICENSE`.
