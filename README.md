# VeriResearch — Citation-Verified Multi-Agent Deep Research Engine

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/ajay2907-dev/cited-research-agent)

**VeriResearch** is a production-ready multi-agent web research engine built with **FastAPI**, **Python**, and a refined **glassmorphism audit UI**. It decomposes complex questions into parallel sub-tasks, enforces strict per-agent token and tool-call budgets, canonicalizes and deduplicates web sources, and verifies every single sentence of the final report against verbatim source quotes before publishing.

## Key Capabilities

- **Zero-Key Instant Demo Mode**: Ships with two complete demo runs (`solid-state-ev` and `wasm-cloud`) executed live through the real `Memory`, `Budget`, and `check_report` verification pipeline.
- **Interactive Audit UI**:
  - **Pipeline Stage Stepper**: Live status across `Planner → Parallel Researchers → Canonical Memory → Citation Gate`, including per-task status (`done` / `partial` / `failed`) and any stripped sentences.
  - **Sentence-Level Citation Inspector**: Click any sentence to inspect its lexical overlap score and supporting verbatim quote; click any `[S#]` badge to filter and jump straight to its canonical source card.
  - **Markdown Copy & Export**: One-click **Copy Markdown** and **Export (.md)** actions with toast notifications, plus downloadable `trace.jsonl` audit logs.
- **Strict Guardrails**: Run-level token caps, per-role ceilings, writer budget reserve, thread-safe cross-agent tool caching, and resilient worker retries.

## Architecture

| Module | File | Responsibility |
| --- | --- | --- |
| **Module 0: Planner** | `app/planner.py` | Extracts and validates JSON plans (`T1..Tn`), deduplicates near-identical questions, caps task count, and performs one retry on `PlanError`. |
| **Module 1: Handoff** | `app/handoff.py` | Executes isolated worker contracts concurrently, retrying `TransientError` once, retrying invalid results with a feedback copy, and failing fast on bugs. |
| **Module 2: ToolBox** | `app/toolbox.py` | Thread-safe tool registry wrapping live web search (`duckduckgo-search`) and page extraction (`httpx` + `BeautifulSoup`) with strict typing, caching, and per-agent caps. |
| **Module 3: Memory** | `app/memory.py` | Canonicalizes URLs (stripping `www.`, fragments, and `utm_*`/tracking params), verifies verbatim quotes against fetched text, and assigns deterministic IDs (`S1..Sn`). |
| **Module 4: Verifier** | `app/verifier.py` | Audits every report sentence as `ok`, `uncited`, `unknown_id`, or `unsupported` using content-word overlap, drives one targeted revision pass, and strips remaining failures. |
| **Module 5: Budget** | `app/budget.py` | Thread-safe run-level token caps, max model calls, per-role ceilings, and writer reserve enforcement. |
| **Orchestrator & API** | `app/orchestrator.py`, `app/main.py` | Coordinates the full pipeline, loads `.env` locally without overriding platform env vars, serves the UI, and exposes JSON/NDJSON endpoints. |

## Local Quickstart (Port 8001)

### Option A — One-Click Launcher

- **Windows**: Double-click `start_app.bat` (or run `.\start_app.bat`)
- **Linux / macOS**: Run `chmod +x start_app.sh && ./start_app.sh`

Both launchers activate `.venv`, start Uvicorn on `http://127.0.0.1:8001/`, wait 2 seconds, and open your browser automatically.

### Option B — Manual Setup

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env       # Optional: add LLM_API_KEY for live web research
pytest -v
uvicorn app.main:app --host 127.0.0.1 --port 8001 --reload
```

Open **`http://127.0.0.1:8001/`** in your browser. Instant Demo Runs work immediately with zero API key; set `LLM_API_KEY` (and optionally `LLM_BASE_URL` / `LLM_MODEL` for OpenAI, Groq, Gemini, or OpenRouter) in `.env` to run live web research.

## API Endpoints

- `GET /` — Interactive VeriResearch web interface
- `GET /api/health` — Server status, LLM configuration flag, and active model
- `GET /api/demos` — List available instant demo runs
- `GET /api/demos/{demo_key}` — Retrieve a verified demo run (`solid-state-ev`, `wasm-cloud`)
- `POST /api/research` — Execute a live multi-agent research run
- `GET /api/trace/{run_id}` — Download execution audit trace as `application/x-ndjson` (`trace.jsonl`)

## Deploy on Render

1. Click the **Deploy to Render** button above, or go to **Render -> New + -> Blueprint** and select `ajay2907-dev/cited-research-agent`.
2. Render automatically reads `render.yaml`:
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
3. Add `LLM_API_KEY` (and optionally `LLM_BASE_URL` / `LLM_MODEL`) under **Environment Variables** in the Render dashboard.
