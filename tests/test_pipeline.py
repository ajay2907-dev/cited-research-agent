"""Unit and integration tests covering Modules 0 through 5, Orchestrator, and FastAPI endpoints."""
import json
import pytest
from fastapi.testclient import TestClient

from app.budget import Budget, BudgetExceeded
from app.handoff import TransientError, handoff, validate_result
from app.main import app
from app.memory import Memory, canonical_url, quote_in_page
from app.orchestrator import ResearchOrchestrator, build_demo_runs
from app.planner import PlanError, parse_plan
from app.toolbox import ToolBox
from app.verifier import build_revision_brief, check_report, strip_failed_sentences


# ---- Module 0: Planner ----
def test_parse_plan_fenced_dedup_and_cap():
    raw = """Here is the plan:
    ```json
    {"tasks": [
      {"id": "intro", "question": " What is Wasm? ", "why": " basics "},
      {"id": "dup", "question": "what is wasm", "why": "duplicate"},
      {"id": "q2", "question": "How fast are cold starts?", "why": 123},
      {"id": "q3", "question": "What is WASI 0.2?"}
    ]}
    ```"""
    tasks = parse_plan(raw, max_tasks=2, min_tasks=2)
    assert tasks == [
        {"id": "T1", "question": "What is Wasm?", "why": "basics"},
        {"id": "T2", "question": "How fast are cold starts?", "why": ""},
    ]


def test_parse_plan_errors():
    with pytest.raises(PlanError, match="JSON"):
        parse_plan("no structured output here")
    with pytest.raises(PlanError):
        parse_plan('[{"question": "Only one"}, {"question": "only one?"}]', min_tasks=2)


# ---- Module 1: Handoff ----
def test_handoff_transient_and_invalid_retry():
    env = {"task_id": "T1", "question": "test"}
    calls = []

    def flaky_worker(e):
        calls.append(dict(e))
        if len(calls) == 1:
            raise TransientError("timeout")
        return {
            "task_id": "T1",
            "status": "done",
            "notes": [{"claim": "c", "quote": "q", "url": "https://example.com"}],
        }

    res = handoff(env, flaky_worker, retries=1)
    assert res["status"] == "done" and res["attempts"] == 2 and res["error"] is None

    # Invalid result retries with a copy containing feedback
    seen_envs = []

    def bad_then_good(e):
        seen_envs.append(dict(e))
        if len(seen_envs) == 1:
            return {"task_id": "T1", "status": "done", "notes": []}
        return {"task_id": "T1", "status": "partial", "notes": []}

    res2 = handoff(env, bad_then_good, retries=1)
    assert res2["status"] == "partial"
    assert "feedback" not in env  # caller envelope untouched
    assert "note" in seen_envs[1]["feedback"]


def test_handoff_bug_fails_immediately():
    def buggy(_):
        raise KeyError("question")

    res = handoff({"task_id": "T1"}, buggy, retries=2)
    assert res["status"] == "failed" and res["attempts"] == 1
    assert res["error"].startswith("KeyError:")


# ---- Module 2: ToolBox ----
def test_toolbox_validation_cache_and_cap():
    counter = {"n": 0}

    def fake_search(query: str, limit: int = 2):
        counter["n"] += 1
        return [f"{query}:{limit}"]

    tb = ToolBox({"search": {"fn": fake_search, "params": {"query": "str", "limit": "int?"}}}, max_calls_per_agent=1)

    # bool is not int
    bad = tb.call("T1", "search", {"query": "bees", "limit": True})
    assert not bad["ok"] and "limit" in bad["error"]

    # real call
    r1 = tb.call("T1", "search", {"query": "bees", "limit": 2})
    assert r1 == {"ok": True, "result": ["bees:2"], "cached": False}

    # cache hit for T2 (key order ignored, not counted)
    r2 = tb.call("T2", "search", {"limit": 2, "query": "bees"})
    assert r2 == {"ok": True, "result": ["bees:2"], "cached": True}
    assert counter["n"] == 1 and tb.hits == 1

    # T1 hits cap on new query
    r3 = tb.call("T1", "search", {"query": "wasps"})
    assert not r3["ok"] and "call limit reached (1) for T1" == r3["error"]


# ---- Module 3: Memory ----
def test_memory_canonical_and_dedup():
    assert canonical_url("http://www.Example.com/a/?utm_source=news&b=2&a=1#intro") == "https://example.com/a?a=1&b=2"
    mem = Memory()
    n1 = mem.add({"task_id": "T1", "claim": "c1", "quote": "Exact   Quote", "url": "http://www.example.com/p/?ref=x"})
    n2 = mem.add({"task_id": "T2", "claim": "c2", "quote": "exact quote", "url": "https://example.com/p/"})
    assert n1 == "N1" and n2 is None
    assert len(mem.source_list()) == 1 and mem.source_list()[0]["id"] == "S1"
    assert quote_in_page("exact quote", "Header text Exact   Quote footer text")


# ---- Module 4: Verifier ----
def test_check_report_statuses():
    sources = {"S1": {"quotes": ["Solid electrolytes enable lithium-metal anodes with higher energy density."]}}
    report = (
        "# Heading Only\n\n"
        "Solid electrolytes enable lithium-metal anodes with higher energy density [S1].\n"
        "Uncited claim here.\n"
        "Ghost citation [S9].\n"
        "Completely unrelated weather forecast [S1]."
    )
    out = check_report(report, sources, min_overlap=0.3)
    assert out["ok"] is False
    assert out["counts"] == {"ok": 1, "uncited": 1, "unknown_id": 1, "unsupported": 1}

    empty = check_report("# Only Heading", sources)
    assert empty["ok"] is False


# ---- Module 5: Budget ----
def test_budget_limits_and_summary():
    b = Budget(total_tokens=1000, per_role={"researcher": 400}, max_calls=3)
    b.charge("researcher:T1", 400)
    with pytest.raises(BudgetExceeded) as exc:
        b.check("researcher:T1")
    assert exc.value.scope == "agent"

    # T2 still has its own researcher cap
    b.check("researcher:T2")
    assert b.remaining("researcher:T2") == 400
    assert b.summary() == {"tokens": 400, "calls": 1, "by_agent": {"researcher:T1": 400}}


# ---- Module 4 extras: Revision Brief & Stripping ----
def test_verifier_revision_brief_and_strip():
    sources = {"S1": {"quotes": ["Solid electrolytes enable lithium-metal anodes with higher energy density."]}}
    report = (
        "## Summary\n\n"
        "Solid electrolytes enable lithium-metal anodes with higher energy density [S1]. "
        "This sentence has no citation at all."
    )
    chk = check_report(report, sources, min_overlap=0.3)
    assert chk["ok"] is False
    brief = build_revision_brief(chk)
    assert "uncited" in brief
    cleaned, removed = strip_failed_sentences(report, chk)
    assert len(removed) == 1
    assert "## Summary" in cleaned
    assert "no citation" not in cleaned
    assert check_report(cleaned, sources, min_overlap=0.3)["ok"] is True


# ---- Orchestrator end-to-end with mocked LLM & ToolBox ----
def test_orchestrator_end_to_end():
    budget = Budget(total_tokens=20000, per_role={"researcher": 5000, "writer": 6000}, max_calls=12)

    class FakeLLM:
        def __init__(self, b: Budget):
            self.budget = b
            self.writer_calls = 0

        def complete(self, agent: str, system: str, user: str, temperature: float = 0.2):
            self.budget.check(agent)
            self.budget.charge(agent, 200)
            if agent == "planner":
                return (
                    json.dumps({
                        "tasks": [
                            {"question": "What is Wasm cold start speed?", "why": "Latency"},
                            {"question": "What does WASI 0.2 standardize?", "why": "Portability"},
                        ]
                    }),
                    200,
                    0.01,
                )
            if agent == "researcher:T1":
                return (
                    json.dumps({
                        "task_id": "T1",
                        "status": "done",
                        "notes": [{
                            "claim": "Wasm sandboxes start in under a millisecond.",
                            "quote": "WebAssembly sandboxes instantiate in sub-millisecond timescales.",
                            "url": "https://example.com/wasm?utm_source=test",
                            "title": "Wasm Guide",
                        }],
                    }),
                    200,
                    0.01,
                )
            if agent == "researcher:T2":
                return (
                    json.dumps({
                        "task_id": "T2",
                        "status": "done",
                        "notes": [{
                            "claim": "WASI 0.2 stabilizes the Component Model.",
                            "quote": "WASI 0.2 stabilizes the Component Model for cross-language modules.",
                            "url": "https://example.com/wasi",
                            "title": "WASI Guide",
                        }],
                    }),
                    200,
                    0.01,
                )
            self.writer_calls += 1
            if self.writer_calls == 1:
                # First draft includes one uncited sentence to test single revision pass
                return (
                    "## Findings\n\n"
                    "WebAssembly sandboxes instantiate in sub-millisecond timescales [S1]. "
                    "Unsupported extra remark without citation.",
                    200,
                    0.01,
                )
            return (
                "## Findings\n\n"
                "WebAssembly sandboxes instantiate in sub-millisecond timescales [S1]. "
                "WASI 0.2 stabilizes the Component Model for cross-language modules [S2].",
                200,
                0.01,
            )

    def fake_search(query: str, limit: int = 3):
        if "WASI" in query:
            return [{"title": "WASI Guide", "url": "https://example.com/wasi", "snippet": "..."}]
        return [{"title": "Wasm Guide", "url": "https://example.com/wasm?utm_source=test", "snippet": "..."}]

    def fake_read(url: str, max_chars: int = 3500):
        if "wasi" in url:
            return {
                "url": url,
                "title": "WASI Guide",
                "text": "Overview: WASI 0.2 stabilizes the Component Model for cross-language modules.",
            }
        return {
            "url": url,
            "title": "Wasm Guide",
            "text": "Benchmark: WebAssembly sandboxes instantiate in sub-millisecond timescales.",
        }

    tb = ToolBox(
        tools={
            "search": {"fn": fake_search, "params": {"query": "str", "limit": "int?"}},
            "read": {"fn": fake_read, "params": {"url": "str", "max_chars": "int?"}},
        },
        max_calls_per_agent=6,
    )
    orch = ResearchOrchestrator(llm=FakeLLM(budget), toolbox=tb, budget=budget, max_tasks=3)
    res = orch.run("WebAssembly in the cloud")

    assert res["mode"] == "live"
    assert res["verification"]["ok"] is True
    assert res["first_draft_verification"]["ok"] is False
    assert len(res["source_list"]) == 2
    assert res["budget"]["calls"] == 5


def test_build_demo_runs_integrity():
    demos = build_demo_runs()
    assert "solid-state-ev" in demos and "wasm-cloud" in demos
    for demo in demos.values():
        assert demo["verification"]["ok"] is True
        assert len(demo["source_list"]) >= 2


# ---- FastAPI Endpoint Tests ----
client = TestClient(app)


def test_api_root_and_health():
    r_root = client.get("/")
    assert r_root.status_code == 200
    assert "VeriResearch" in r_root.text
    assert "pipelineStepper" in r_root.text
    assert "exportReport()" in r_root.text
    assert "loadingSkeleton" in r_root.text

    r_js = client.get("/static/app.js")
    assert r_js.status_code == 200
    assert "focusSource" in r_js.text

    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    data = r_health.json()
    assert data["status"] == "ok"
    assert isinstance(data["llm_configured"], bool)
    assert isinstance(data["model"], str) and data["model"]


def test_api_demos_list_and_detail():
    r_list = client.get("/api/demos")
    assert r_list.status_code == 200
    demos = r_list.json()["demos"]
    keys = {d["key"] for d in demos}
    assert "solid-state-ev" in keys
    assert "wasm-cloud" in keys

    r_ev = client.get("/api/demos/solid-state-ev")
    assert r_ev.status_code == 200
    ev = r_ev.json()
    assert ev["run_id"] == "demo-ev-01"
    assert ev["verification"]["ok"] is True
    assert len(ev["tasks"]) == 3
    assert len(ev["source_list"]) == 3
    assert ev["budget"]["tokens"] > 0

    r_wasm = client.get("/api/demos/wasm-cloud")
    assert r_wasm.status_code == 200
    wasm = r_wasm.json()
    assert wasm["run_id"] == "demo-wasm-02"
    assert wasm["verification"]["ok"] is True
    assert len(wasm["tasks"]) == 2
    assert len(wasm["source_list"]) == 2

    r_404 = client.get("/api/demos/does-not-exist")
    assert r_404.status_code == 404


def test_api_trace_endpoint():
    r_trace = client.get("/api/trace/demo-ev-01")
    assert r_trace.status_code == 200
    assert "application/x-ndjson" in r_trace.headers["content-type"]
    assert 'trace-demo-ev-01.jsonl' in r_trace.headers.get("content-disposition", "")
    lines = [line for line in r_trace.text.strip().splitlines() if line]
    assert len(lines) >= 1
    first_event = json.loads(lines[0])
    assert first_event["run_id"] == "demo-ev-01"

    r_missing = client.get("/api/trace/missing-run-id")
    assert r_missing.status_code == 404


def test_api_research_requires_api_key(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "your_api_key_here")
    r = client.post("/api/research", json={"topic": "Solid state batteries"})
    assert r.status_code == 400
    assert "LLM_API_KEY" in r.json()["detail"]
