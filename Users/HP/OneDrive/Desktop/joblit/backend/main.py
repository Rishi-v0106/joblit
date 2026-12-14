"""FastAPI application. Thin HTTP layer -- all logic lives in the agents.

Orchestration note: Python decides what runs next, the model decides what the
content is. There is no agent-to-agent conversation anywhere in this codebase,
and that is deliberate -- free-form agent chat is where these projects turn into
unreproducible, unbounded-cost systems.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from . import config, db, llm, resume_parser
from .agents import advisor, discovery, intake

app = FastAPI(title="JobPilot", version="0.1.0")
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
)

FRONTEND = Path(__file__).resolve().parent.parent / "frontend" / "index.html"
USER = config.DEMO_USER


@app.on_event("startup")
def _startup() -> None:
    db.init_db()


# --- meta -------------------------------------------------------------------

@app.get("/api/health")
def health():
    from .sources.registry import active_sources
    return {
        "status": "ok",
        "llm_mode": "mock" if config.MOCK_MODE else "live",
        "models": {"smart": config.MODEL_SMART, "fast": config.MODEL_FAST},
        "sources": [s.name for s in active_sources()],
    }


@app.get("/api/usage")
def usage():
    return llm.cost_summary()


# --- Agent 1: intake --------------------------------------------------------

@app.post("/api/profile/resume")
async def upload_resume(file: UploadFile = File(...)):
    data = await file.read()
    if not data:
        raise HTTPException(400, "Empty file.")
    if len(data) > 8 * 1024 * 1024:
        raise HTTPException(400, "File too large (8MB max).")
    try:
        text = resume_parser.extract_text(file.filename, data)
    except resume_parser.ParseError as exc:
        raise HTTPException(422, str(exc))
    if len(text.strip()) < 80:
        raise HTTPException(422, "Could not read enough text from that file.")

    result = intake.parse_resume(USER, file.filename, text)
    result["questions"] = intake.build_questions(result["parsed"])
    result["chars_extracted"] = len(text)
    return result


class ProfileIn(BaseModel):
    resume_id: int
    answers: dict = {}


@app.post("/api/profile")
def save_profile(body: ProfileIn):
    with db.cursor() as conn:
        row = conn.execute("SELECT parsed_json FROM resumes WHERE id = ? AND user_id = ?",
                           (body.resume_id, USER)).fetchone()
    if not row:
        raise HTTPException(404, "Resume not found.")
    parsed = db.loads(row["parsed_json"], {})
    return intake.save_profile(USER, body.resume_id, parsed, body.answers)


@app.get("/api/profile")
def get_profile():
    profile = intake.get_profile(USER)
    if not profile:
        raise HTTPException(404, "No profile yet.")
    return profile


# --- Agent 2: discovery -----------------------------------------------------

@app.post("/api/jobs/discover")
async def discover():
    try:
        report = await discovery.run(USER)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    report["notifications"] = advisor.run_notifications(USER)
    return report


@app.get("/api/jobs")
def jobs(status: str | None = None, min_score: float = 0):
    return discovery.list_matches(USER, status, min_score)


class StatusIn(BaseModel):
    status: str


@app.post("/api/jobs/{match_id}/status")
def job_status(match_id: int, body: StatusIn):
    if body.status not in {"new", "seen", "saved", "dismissed", "applied"}:
        raise HTTPException(400, "Invalid status.")
    discovery.set_status(USER, match_id, body.status)
    return {"ok": True}


# --- Agent 3: advisor -------------------------------------------------------

class CritiqueIn(BaseModel):
    resume_id: int | None = None
    job_id: int | None = None
    target_role: str = ""


@app.post("/api/resume/critique")
def resume_critique(body: CritiqueIn):
    try:
        return advisor.critique(USER, body.resume_id, body.job_id, body.target_role)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.get("/api/resume/gaps")
def resume_gaps():
    return advisor.gap_analysis(USER)


@app.get("/api/notifications")
def notifications():
    return advisor.list_notifications(USER)


@app.post("/api/notifications/run")
def notifications_run():
    return advisor.run_notifications(USER)


# --- reset (prototype convenience) ------------------------------------------

@app.post("/api/reset")
def reset():
    with db.cursor() as conn:
        for t in ("resumes", "profiles", "job_matches", "critiques",
                  "notifications", "agent_runs", "llm_cache"):
            conn.execute(f"DELETE FROM {t}")
    return {"ok": True}


# --- frontend ---------------------------------------------------------------

@app.get("/")
def index():
    if FRONTEND.exists():
        return FileResponse(FRONTEND)
    return JSONResponse({"detail": "frontend/index.html missing"}, 404)
