# VeriResearch — Citation-Verified Multi-Agent Deep Research Engine

**Deterministic multi-agent web research with verbatim quote verification, URL canonicalization, token/tool guardrails, and sentence-level citation auditing.**

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Tests](https://img.shields.io/badge/pytest-15%20passing-10B981?logo=pytest&logoColor=white)](tests/test_pipeline.py)
[![Deploy to Render](https://img.shields.io/badge/Render-Blueprint%20Ready-46E3B7?logo=render&logoColor=0f172a)](https://render.com/deploy?repo=https://github.com/ajay2907-dev/cited-research-agent)

**Live Demo (Render):** [https://cited-research-agent.onrender.com](https://cited-research-agent.onrender.com)

---

## Problem & Core Guarantees

Standard LLM research agents often fabricate citations, cite the same page under multiple tracking URLs, or exhaust token budgets before reaching synthesis. **VeriResearch** replaces implicit trust in model prose with **deterministic software gates** at every stage of the pipeline:

| Failure Mode | VeriResearch Guarantee |
| --- | --- |
| **Hallucinated quotes** | Every extracted note must pass `quote_in_page()` substring verification against the actual fetched page text before entering memory. |
| **Duplicate / noisy sources** | `canonical_url()` normalizes `http` -> `https`, strips `www.`, trailing slashes, fragments, and `utm_*` / `fbclid` / `gclid` / `ref` / `mc_*` tracking parameters so identical pages collapse to one deterministic source ID (`S1..Sn`). |
| **Unsupported or uncited claims** | `check_report()` audits every report sentence against its cited source quotes using content-word lexical overlap (`min_overlap`, default `0.3`). Failures trigger **one** targeted revision brief (`build_revision_brief()`), and any sentence still failing is deterministically removed by `strip_failed_sentences()`. |
| **Runaway token & tool spend** | `Budget` enforces thread-safe run-level token caps, max model calls, per-role ceilings (`researcher`, `writer`), and a protected `writer_reserve` so research halts gracefully before starving final synthesis. `ToolBox` caps calls per agent and caches repeated queries across workers. |
| **Fragile worker failures** | `handoff()` retries `TransientError` (rate limits, timeouts, dropped connections) once, retries contract-invalid JSON once with a non-mutating feedback copy, and fails fast on code bugs. |

---

## System Architecture & Pipeline Flow

```mermaid
flowchart LR
    U["User Topic"] --> P["Module 0: Planner\n(T1..Tn JSON Plan)"]
    P --> H["Module 1: Parallel Handoff Workers\n(ThreadPoolExecutor + Retries)"]
    H <--> TB["Module 2: Cached ToolBox\n(DuckDuckGo Search + Page Read)"]
    H --> M["Module 3: Canonical Memory\n(URL Dedup + Quote-in-Page Gate\nS1..Sn / N1..Nn)"]
    M --> W["Writer LLM\n(Markdown Synthesis)"]
    W --> V["Module 4: Citation Verification Gate\n(Sentence Overlap Audit)"]
    V -->|"1 Targeted Revision"| W
    V -->|"Strip Still-Failing Sentences"| R["Verified Report + trace.jsonl"]

    B["Module 5: Budget Guardrail\n(Total Cap · Per-Role · Writer Reserve)"] -.-> P
    B -.-> H
    B -.-> W
```

### Module-by-Module Breakdown

| Module | File | Key Components & Responsibilities |
| --- | --- | --- |
| **Module 0: Planner** | `app/planner.py` | `extract_json()`, `parse_plan()`, `PlanError` — Parses raw or fenced JSON plans, deduplicates case/punctuation-equivalent questions, caps to `max_tasks` (default `2..5`), and supports a single planner retry on schema errors. |
| **Module 1: Handoff** | `app/handoff.py` | `validate_result()`, `handoff()`, `TransientError` — Validates worker contracts (`task_id`, `status` in `done`/`partial`, non-empty `claim`/`quote`/`url` starting with `http(s)://`), retries transient failures once, retries invalid outputs once with an isolated `feedback` envelope copy, and never raises unhandled worker exceptions. |
| **Module 2: ToolBox** | `app/toolbox.py` | `ToolBox`, `web_search()`, `web_read()`, `build_default_toolbox()` — Thread-safe tool registry with strict argument validation (`bool` rejected for `int`), cross-agent argument-normalized result caching, per-agent call caps, DuckDuckGo search, and `httpx` + `BeautifulSoup` text extraction. |
| **Module 3: Memory** | `app/memory.py` | `canonical_url()`, `quote_in_page()`, `Memory` — Canonicalizes URLs, deduplicates `(canonical_url, normalized_quote)` pairs, assigns deterministic `S1..Sn` and `N1..Nn` IDs in task order, and exports `sources_for_checker()`. |
| **Module 4: Verifier** | `app/verifier.py` | `split_sentences()`, `content_words()`, `overlap()`, `check_report()`, `build_revision_brief()`, `strip_failed_sentences()` — Audits every sentence as `ok`, `uncited`, `unknown_id`, or `unsupported`, builds targeted revision briefs, and strips any sentence still failing post-revision while preserving Markdown headings. |
| **Module 5: Budget** | `app/budget.py` | `Budget`, `BudgetExceeded` — Thread-safe tracking of total tokens, total model calls, and per-agent role caps (`researcher:T1`, `writer`, etc.) via `check()`, `charge()`, `remaining()`, `total_remaining()`, and `summary()`. |
| **LLM Adapter** | `app/llm.py` | `TeamLLM` — OpenAI-compatible chat client supporting OpenAI, Groq, Gemini, and OpenRouter; enforces `budget.check()` before calls, translates rate-limit/timeout/connection errors to `TransientError`, and charges actual (or estimated) token usage afterward. |
| **Orchestrator** | `app/orchestrator.py` | `ResearchOrchestrator`, `build_demo_runs()` — Wires Modules 0–5 end-to-end with concurrent worker execution, `writer_reserve` halting, single-pass citation revision, structured UTC trace logging, and two real-pipeline demo runs. |
| **FastAPI Server** | `app/main.py` | Loads `.env` locally without overriding platform environment variables, serves the glassmorphism SPA from `static/`, stores run telemetry in `RUN_STORE`, and exposes health, demo, live research, and NDJSON trace endpoints. |

---

## Interactive UI Features

Built in `static/index.html` and `static/app.js` with a refined dark slate glassmorphism aesthetic (**Inter** + **JetBrains Mono** typography, subtle gradient borders, smooth transitions, and responsive desktop/mobile layouts):

- **Citation Inspector**: Click any sentence in the rendered report to highlight it and inspect its verification status (`VERIFIED`, `UNSUPPORTED`, `UNCITED`, `UNKNOWN ID`), animated lexical overlap bar, and verbatim supporting quotes. Clicking any inline `[S#]` badge filters and smoothly scrolls to the matching card in **Canonical Sources (Memory)** with a highlight pulse and one-click `Show All` reset.
- **Pipeline Stage Stepper**: Visualizes all four stages (`Planner → Parallel Researchers → Canonical Memory → Citation Gate`), surfacing worker completion counts (`done` / `partial` / `failed`), tool cache hits, and any sentences stripped by the citation gate.
- **Live Budget & ToolBox Telemetry**: Displays a color-coded token budget progress bar (emerald `< 65%`, amber `65%–84%`, rose `≥ 85%`), remaining tokens, elapsed time, model calls, tool cache hits, and per-agent proportional usage bars.
- **Copy Markdown & Export (.md)**: One-click **Copy Markdown** and **Export (.md)** header actions package the report together with formatted `## Canonical Sources` references and confirm via bottom-right toast notifications.
- **Skeleton Shimmer Loaders & Audit Trace**: Displays animated skeleton placeholders during live web research runs and lets users inspect or download the full event log as `trace-{run_id}.jsonl`.
- **Zero-API-Key Instant Demo Runs**: Two built-in demos — **Solid-State EV Batteries** (`demo-ev-01`) and **WebAssembly & WASI 0.2** (`demo-wasm-02`) — run live through `Memory`, `Budget`, and `check_report()` with zero external API keys required.

---

## API Endpoints

| Method | Endpoint | Input / Path Params | Description |
| --- | --- | --- | --- |
| `GET` | `/` | — | Serves the interactive VeriResearch web interface (`static/index.html`). |
| `GET` | `/static/{path}` | Static asset path | Serves frontend assets (e.g., `/static/app.js`). |
| `GET` | `/api/health` | — | Returns server status (`"ok"`), whether a non-placeholder `LLM_API_KEY` is configured (`llm_configured`), and the active `model`. |
| `GET` | `/api/demos` | — | Lists available zero-key demo runs with `key`, `run_id`, `topic`, and task count. |
| `GET` | `/api/demos/{demo_key}` | `solid-state-ev` \| `wasm-cloud` | Returns the full verified run payload (report, sentence audit, sources, budget telemetry, trace). Returns `404` for unknown keys. |
| `POST` | `/api/research` | JSON body: `topic` (3–240 chars), `max_tasks` (2–5, default `3`), `total_tokens` (4000–100000, default `24000`), `min_overlap` (0.1–0.9, default `0.3`) | Executes a live multi-agent research run and caches it in `RUN_STORE`. Returns `400` if `LLM_API_KEY` is unset or still the placeholder value. |
| `GET` | `/api/trace/{run_id}` | Run ID (e.g., `demo-ev-01`) | Downloads the structured execution audit trace as `application/x-ndjson` (`trace-{run_id}.jsonl`). Returns `404` if not found. |

---

## Project Structure

```text
cited-research-agent/
├── app/
│   ├── __init__.py          # Package marker
│   ├── planner.py           # Module 0: JSON plan extraction, dedup & validation
│   ├── handoff.py           # Module 1: Worker contract checks & resilient retries
│   ├── toolbox.py           # Module 2: Thread-safe cached ToolBox + DuckDuckGo/httpx tools
│   ├── memory.py            # Module 3: URL canonicalization, quote verification & source IDs
│   ├── verifier.py          # Module 4: Sentence-level citation gate, revision brief & stripping
│   ├── budget.py            # Module 5: Thread-safe token, call & per-role budget guardrails
│   ├── llm.py               # OpenAI-compatible LLM wrapper with Budget & TransientError wiring
│   ├── orchestrator.py      # End-to-end multi-agent pipeline + instant demo builders
│   └── main.py              # FastAPI application, .env loader & API routes
├── static/
│   ├── index.html           # Glassmorphism SPA layout, Pipeline Stepper & skeleton loaders
│   └── app.js               # Interactive Citation Inspector, source filtering, copy/export & toasts
├── tests/
│   └── test_pipeline.py     # 15 unit, orchestrator integration & FastAPI TestClient tests
├── .env.example             # Sample OpenAI / Groq / Gemini environment configuration
├── .gitignore               # Ignores .env, .venv/, caches, *.lnk, and trace*.jsonl
├── pytest.ini               # Pytest discovery & pythonpath config
├── render.yaml              # Render Blueprint configuration (Python 3.11.9 + dynamic $PORT)
├── requirements.txt         # Python dependencies
├── start_app.bat            # Windows one-click launcher (activates .venv, port 8001, opens browser)
├── start_app.sh             # Linux/macOS one-click launcher (activates .venv, port 8001, opens browser)
└── README.md                # Project documentation
```

---

## Local Quickstart (Port 8001)

VeriResearch runs locally on **port `8001`** (`http://127.0.0.1:8001/`) so it avoids conflicts with services commonly bound to port `8000`.

### Option 1 — One-Click Launch

After creating `.venv` and installing dependencies (see Option 2), launch with a single command or double-click:

- **Windows**: Double-click `start_app.bat` (or run `.\start_app.bat`)
- **Linux / macOS**:
  ```bash
  chmod +x start_app.sh
  ./start_app.sh
  ```

Both launchers activate `.venv`, start `uvicorn app.main:app --host 127.0.0.1 --port 8001 --reload`, wait 2 seconds, and automatically open `http://127.0.0.1:8001/` in your default browser.

### Option 2 — Manual `.venv` Setup

```bash
# 1. Clone and enter the repository
git clone https://github.com/ajay2907-dev/cited-research-agent.git
cd cited-research-agent

# 2. Create and activate a virtual environment
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# Windows CMD:        .venv\Scripts\activate.bat
# Linux / macOS:      source .venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. (Optional) Configure API key for live web research
cp .env.example .env

# 5. Run the test suite (15 tests across Modules 0–5, Orchestrator & FastAPI routes)
pytest -v

# 6. Start the server on port 8001
uvicorn app.main:app --host 127.0.0.1 --port 8001 --reload
```

Open **[http://127.0.0.1:8001/](http://127.0.0.1:8001/)** — both Instant Demo Runs work out of the box with no API key.

### `.env` Configuration (OpenAI, Groq, Gemini)

`app/main.py` automatically loads `.env` at startup using `os.environ.setdefault()` (so OS/Render environment variables always take precedence). Choose any OpenAI-compatible provider:

**OpenAI (default)**
```env
LLM_API_KEY=sk-...
LLM_BASE_URL=
LLM_MODEL=gpt-4o-mini
```

**Groq**
```env
LLM_API_KEY=gsk_...
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_MODEL=llama-3.3-70b-versatile
```

**Google Gemini (OpenAI-compatible endpoint)**
```env
LLM_API_KEY=AIza...
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
LLM_MODEL=gemini-2.0-flash
```

---

## Render Deployment Guide

This repository ships with a production-ready [render.yaml](render.yaml) Blueprint:

```yaml
services:
  - type: web
    name: cited-research-agent
    runtime: python
    plan: free
    buildCommand: pip install -r requirements.txt
    startCommand: uvicorn app.main:app --host 0.0.0.0 --port $PORT
    envVars:
      - key: PYTHON_VERSION
        value: 3.11.9
      - key: LLM_API_KEY
        sync: false
      - key: LLM_BASE_URL
        value: ""
      - key: LLM_MODEL
        value: gpt-4o-mini
```

### Deploy Steps

1. Click **[Deploy to Render](https://render.com/deploy?repo=https://github.com/ajay2907-dev/cited-research-agent)**, or open the Render Dashboard -> **New + -> Blueprint** and connect `ajay2907-dev/cited-research-agent`.
2. Render detects `render.yaml` automatically, provisions Python `3.11.9`, runs `pip install -r requirements.txt`, and binds Uvicorn to Render's dynamic `$PORT`.
3. Under **Environment Variables**, configure:
   - `LLM_API_KEY` — Your OpenAI, Groq, Gemini, or OpenRouter API key *(leave blank to run in Demo Mode only)*
   - `LLM_BASE_URL` — Leave empty for OpenAI, or set your provider's OpenAI-compatible base URL
   - `LLM_MODEL` — Model name (e.g., `gpt-4o-mini`, `llama-3.3-70b-versatile`, `gemini-2.0-flash`)
4. Once deployed, verify `GET https://cited-research-agent.onrender.com/api/health` returns `{"status": "ok", ...}`.
