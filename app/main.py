"""FastAPI server for the Citation-Verified Multi-Agent Deep Research Engine."""
import json
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.budget import Budget
from app.llm import TeamLLM
from app.orchestrator import ResearchOrchestrator, build_demo_runs

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"


def _load_dotenv(env_path: Path) -> None:
    """Load key=value pairs from .env without overriding existing environment variables."""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


_load_dotenv(BASE_DIR / ".env")


def _is_llm_configured() -> bool:
    key = os.getenv("LLM_API_KEY", "").strip()
    return bool(key) and key != "your_api_key_here"


app = FastAPI(
    title="VeriResearch — Citation-Verified Multi-Agent Research Engine",
    version="1.0.0",
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

DEMOS = build_demo_runs()
RUN_STORE: dict[str, dict] = {d["run_id"]: d for d in DEMOS.values()}


class ResearchRequest(BaseModel):
    topic: str = Field(..., min_length=3, max_length=240)
    max_tasks: int = Field(default=3, ge=2, le=5)
    total_tokens: int = Field(default=24000, ge=4000, le=100000)
    min_overlap: float = Field(default=0.3, ge=0.1, le=0.9)


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "llm_configured": _is_llm_configured(),
        "model": os.getenv("LLM_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini",
    }


@app.get("/api/demos")
def list_demos():
    return {
        "demos": [
            {"key": k, "run_id": v["run_id"], "topic": v["topic"], "tasks": len(v["tasks"])}
            for k, v in DEMOS.items()
        ]
    }


@app.get("/api/demos/{demo_key}")
def get_demo(demo_key: str):
    if demo_key not in DEMOS:
        raise HTTPException(status_code=404, detail="Demo not found")
    return DEMOS[demo_key]


@app.post("/api/research")
def run_research(req: ResearchRequest):
    if not _is_llm_configured():
        raise HTTPException(
            status_code=400,
            detail="LLM_API_KEY is not set on this server. Select a Demo Run above or configure LLM_API_KEY in .env or Render Environment Variables.",
        )

    budget = Budget(
        total_tokens=req.total_tokens,
        per_role={"researcher": max(3000, req.total_tokens // 4), "writer": max(4000, req.total_tokens // 3)},
        max_calls=18,
    )
    llm = TeamLLM(budget=budget)
    orchestrator = ResearchOrchestrator(
        llm=llm,
        budget=budget,
        max_tasks=req.max_tasks,
        writer_reserve=min(4500, req.total_tokens // 4),
        min_overlap=req.min_overlap,
    )
    try:
        result = orchestrator.run(req.topic.strip())
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"{type(exc).__name__}: {exc}") from exc

    RUN_STORE[result["run_id"]] = result
    return result


@app.get("/api/trace/{run_id}", response_class=PlainTextResponse)
def download_trace(run_id: str):
    run = RUN_STORE.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run trace not found")
    lines = [json.dumps(event) for event in run.get("trace", [])]
    content = ("\n".join(lines) + "\n") if lines else ""
    return PlainTextResponse(
        content=content,
        media_type="application/x-ndjson",
        headers={"Content-Disposition": f'attachment; filename="trace-{run_id}.jsonl"'},
    )
