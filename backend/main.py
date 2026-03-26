"""
backend/main.py
================
FastAPI Backend Server

Exposes the following REST + SSE endpoints:

    POST   /api/generate              Start a repo generation job
    GET    /api/generate/{job_id}/stream  SSE stream of live progress + file deltas
    GET    /api/jobs                  List all jobs (history)
    GET    /api/jobs/{job_id}         Get job status and result
    GET    /api/guidelines            List available guideline presets
    GET    /api/health                Health check (includes MCP connectivity)

Architecture:
    - Job submissions are processed asynchronously using asyncio background tasks.
    - Each job has a unique UUID. The frontend polls /stream for live updates.
    - Job state is held in-memory (dict). For production, replace with Redis or a DB.
    - CORS is open for local dev. Restrict origins in production via CORS_ORIGINS env var.
"""

import asyncio
import json
import logging
import os
import uuid
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import AsyncGenerator

from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, HttpUrl, field_validator

from services.claude_client import ClaudeClient
from services.confluence_mcp import ConfluenceMCPClient
from services.context_builder import ContextBuilder
from services.repo_writer import RepoWriter

# Load .env file for local development
load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
)
logger = logging.getLogger("main")

app = FastAPI(
    title="Repo Generator API",
    description="AI-powered data engineering repo generator backed by Claude + Confluence MCP",
    version="1.0.0",
)

# ---------------------------------------------------------------------------
# CORS — allow the React dev server and any configured origins
# ---------------------------------------------------------------------------
cors_origins = os.getenv("CORS_ORIGINS", "http://localhost:5173,http://localhost:3001").split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# In-memory job store (replace with Redis/DB for production)
# ---------------------------------------------------------------------------

class JobStatus(str, Enum):
    PENDING    = "pending"
    FETCHING   = "fetching"       # Fetching Confluence pages
    BUILDING   = "building"       # Building Claude prompt
    GENERATING = "generating"     # Claude is generating
    WRITING    = "writing"        # Writing files to disk
    DONE       = "done"
    FAILED     = "failed"


class Job:
    """Represents a single repo generation job."""
    def __init__(self, job_id: str, request: "GenerateRequest") -> None:
        self.job_id = job_id
        self.request = request
        self.status = JobStatus.PENDING
        self.created_at = datetime.utcnow().isoformat()
        self.completed_at: str | None = None
        self.output_dir: str | None = None
        self.file_count: int = 0
        self.error: str | None = None
        self.events: list[str] = []         # SSE event log for late subscribers
        self._event_queue: asyncio.Queue = asyncio.Queue()

    def push(self, event_type: str, data: dict) -> None:
        """Push an SSE event to the queue and append to event log."""
        payload = json.dumps({"type": event_type, **data})
        self._event_queue.put_nowait(payload)
        self.events.append(payload)

    async def stream(self) -> AsyncGenerator[str, None]:
        """Yield SSE-formatted events from the queue until the job ends."""
        # Replay any events already in the log (for late subscribers)
        for event in self.events:
            yield f"data: {event}\n\n"

        while True:
            try:
                payload = await asyncio.wait_for(
                    self._event_queue.get(), timeout=30.0
                )
                yield f"data: {payload}\n\n"
                data = json.loads(payload)
                if data.get("type") in ("done", "error"):
                    break
            except asyncio.TimeoutError:
                # Send keepalive comment to prevent client timeout
                yield ": keepalive\n\n"


# Global in-memory job registry
_jobs: dict[str, Job] = {}


# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------

class GenerateRequest(BaseModel):
    """Request body for POST /api/generate."""
    urls: list[str]
    guideline: str = "pyspark_delta"
    output_dir: str
    overrides: dict = {}

    @field_validator("urls")
    @classmethod
    def urls_not_empty(cls, v: list[str]) -> list[str]:
        if not v:
            raise ValueError("At least one Confluence URL is required.")
        return v

    @field_validator("output_dir")
    @classmethod
    def output_dir_not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("output_dir cannot be empty.")
        return v


class GenerateResponse(BaseModel):
    """Response for POST /api/generate — returns job ID immediately."""
    job_id: str
    status: JobStatus
    stream_url: str


# ---------------------------------------------------------------------------
# Background job runner
# ---------------------------------------------------------------------------

async def run_generation_job(job: Job) -> None:
    """
    Execute the full repo generation pipeline asynchronously.

    Steps:
        1. Fetch Confluence pages via MCP
        2. Build system prompt + user message
        3. Stream Claude API response
        4. Write files to disk
        5. Push status events throughout

    Args:
        job: The Job object to process.
    """
    req = job.request
    confluence = ConfluenceMCPClient()
    claude = ClaudeClient()

    try:
        # ── Step 1: Fetch Confluence pages ──────────────────────────────────
        job.status = JobStatus.FETCHING
        job.push("status", {"step": "fetching", "message": "Fetching Confluence pages..."})
        logger.info("[job=%s] Fetching %d Confluence page(s)", job.job_id, len(req.urls))

        pages = await confluence.fetch_pages(req.urls)
        job.push("status", {
            "step": "fetching",
            "message": f"Fetched {len(pages)} page(s)",
            "page_titles": [p.title for p in pages],
        })

        # ── Step 2: Build context ────────────────────────────────────────────
        job.status = JobStatus.BUILDING
        job.push("status", {"step": "building", "message": "Building Claude prompt..."})

        builder = ContextBuilder(guideline_name=req.guideline)
        system_prompt = builder.build_system_prompt()
        user_message = builder.build_user_message(pages, overrides=req.overrides)

        token_estimate = builder.estimate_token_count(system_prompt + user_message)
        job.push("status", {
            "step": "building",
            "message": f"Prompt ready (~{token_estimate:,} tokens)",
        })

        # ── Step 3: Generate with Claude ─────────────────────────────────────
        job.status = JobStatus.GENERATING
        job.push("status", {"step": "generating", "message": "Claude is generating files..."})

        full_response_parts: list[str] = []
        async for delta in claude.generate_repo_stream(system_prompt, user_message, job.job_id):
            if delta == "__DONE__":
                break
            full_response_parts.append(delta)
            # Stream raw delta to frontend for live preview
            job.push("delta", {"text": delta})

        full_response = "".join(full_response_parts)
        job.push("status", {"step": "generating", "message": "Generation complete."})

        # ── Step 4: Write files ──────────────────────────────────────────────
        job.status = JobStatus.WRITING
        job.push("status", {"step": "writing", "message": "Writing files to disk..."})

        writer = RepoWriter(output_dir=req.output_dir)
        result = writer.write(full_response)
        writer.write_manifest(result)

        job.file_count = result.file_count
        job.output_dir = str(result.output_dir)

        if result.errors:
            for err in result.errors:
                job.push("warning", {"message": err})

        # ── Done ─────────────────────────────────────────────────────────────
        job.status = JobStatus.DONE
        job.completed_at = datetime.utcnow().isoformat()
        job.push("done", {
            "file_count": result.file_count,
            "output_dir": str(result.output_dir),
            "files": [
                {"path": f.relative_path, "size": f.size_bytes}
                for f in result.files
            ],
        })
        logger.info(
            "[job=%s] Done. %d files written to %s",
            job.job_id, result.file_count, result.output_dir,
        )

    except Exception as exc:
        job.status = JobStatus.FAILED
        job.error = str(exc)
        job.push("error", {"message": str(exc)})
        logger.error("[job=%s] Job failed: %s", job.job_id, exc, exc_info=True)

    finally:
        await confluence.close()
        await claude.close()


# ---------------------------------------------------------------------------
# API Routes
# ---------------------------------------------------------------------------

@app.post("/api/generate", response_model=GenerateResponse, status_code=202)
async def generate(request: GenerateRequest, background_tasks: BackgroundTasks):
    """
    Submit a new repo generation job.

    Returns immediately with a job_id and stream_url.
    The frontend should then connect to /api/generate/{job_id}/stream
    to receive live progress events.
    """
    job_id = str(uuid.uuid4())
    job = Job(job_id=job_id, request=request)
    _jobs[job_id] = job

    background_tasks.add_task(run_generation_job, job)
    logger.info("[job=%s] Job created. guideline=%s, urls=%d", job_id, request.guideline, len(request.urls))

    return GenerateResponse(
        job_id=job_id,
        status=JobStatus.PENDING,
        stream_url=f"/api/generate/{job_id}/stream",
    )


@app.get("/api/generate/{job_id}/stream")
async def stream_job(job_id: str):
    """
    SSE stream for live repo generation progress.

    Returns a stream of newline-delimited JSON events:
        {"type": "status",     "step": "...", "message": "..."}
        {"type": "delta",      "text": "..."}     ← raw Claude output
        {"type": "warning",    "message": "..."}
        {"type": "done",       "file_count": N, "files": [...]}
        {"type": "error",      "message": "..."}

    Late subscribers receive all past events replayed before live ones.
    """
    if job_id not in _jobs:
        raise HTTPException(status_code=404, detail="Job not found")

    job = _jobs[job_id]

    return StreamingResponse(
        job.stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",      # Disable nginx buffering for SSE
        },
    )


@app.get("/api/jobs")
async def list_jobs():
    """Return all jobs ordered by creation time (newest first)."""
    return [
        {
            "job_id": j.job_id,
            "status": j.status,
            "created_at": j.created_at,
            "completed_at": j.completed_at,
            "file_count": j.file_count,
            "output_dir": j.output_dir,
            "guideline": j.request.guideline,
            "error": j.error,
        }
        for j in sorted(_jobs.values(), key=lambda x: x.created_at, reverse=True)
    ]


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str):
    """Get detailed status and result for a specific job."""
    if job_id not in _jobs:
        raise HTTPException(status_code=404, detail="Job not found")
    job = _jobs[job_id]
    return {
        "job_id": job.job_id,
        "status": job.status,
        "created_at": job.created_at,
        "completed_at": job.completed_at,
        "output_dir": job.output_dir,
        "file_count": job.file_count,
        "error": job.error,
        "request": job.request.model_dump(),
    }


@app.get("/api/guidelines")
async def list_guidelines():
    """Return available guideline presets from the guidelines/ directory."""
    guidelines_dir = Path(__file__).parent / "guidelines"
    presets = []
    for f in sorted(guidelines_dir.glob("*.md")):
        content = f.read_text(encoding="utf-8")
        # Extract first line as description if it starts with #
        lines = content.splitlines()
        description = lines[0].lstrip("# ").strip() if lines else f.stem
        presets.append({"name": f.stem, "description": description, "size_chars": len(content)})
    return presets


@app.get("/api/health")
async def health():
    """
    Health check endpoint.
    Checks FastAPI liveness and MCP server connectivity.
    """
    confluence = ConfluenceMCPClient()
    mcp_ok = await confluence.health_check()
    await confluence.close()

    return {
        "status": "ok",
        "mcp_connected": mcp_ok,
        "anthropic_key_set": bool(os.getenv("ANTHROPIC_API_KEY")),
    }
