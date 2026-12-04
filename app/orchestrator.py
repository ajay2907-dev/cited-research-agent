"""End-to-end Multi-Agent Research Orchestrator wiring Modules 0 through 5."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import threading
import time
import uuid

from app.budget import Budget, BudgetExceeded
from app.handoff import handoff
from app.llm import TeamLLM
from app.memory import Memory, quote_in_page
from app.planner import PlanError, extract_json, parse_plan
from app.toolbox import ToolBox, build_default_toolbox
from app.verifier import build_revision_brief, check_report, strip_failed_sentences


PLANNER_SYSTEM = """You are a research planner. Break the user's topic into 2 to {max_tasks} distinct,
non-overlapping sub-questions that can be researched independently.
Return ONLY valid JSON: {{"tasks": [{{"question": "...", "why": "..."}}]}}."""

RESEARCHER_SYSTEM = """You are a focused web researcher assigned ONE sub-question.
You are given search results and fetched page excerpts. Extract 1 to 3 factual notes that directly
answer your sub-question.
CRITICAL: Each "quote" MUST be copied verbatim from the provided page text.
Return ONLY valid JSON:
{{
  "task_id": "{task_id}",
  "status": "done",
  "notes": [
    {{"claim": "...", "quote": "exact verbatim sentence from page", "url": "https://...", "title": "..."}}
  ]
}}
If no relevant evidence was found, return {{"task_id": "{task_id}", "status": "partial", "notes": []}}."""

WRITER_SYSTEM = """You are a technical research writer. Write a concise, well-structured Markdown report
answering the topic using ONLY the verified notes provided.
RULES:
1. Every factual sentence MUST end with one or more citations like [S1] or [S2].
2. Reuse key factual terms from the cited source's quote so every claim is directly verifiable.
3. Never invent source IDs or claims not present in the notes.
4. Use ## headings for structure."""


class ResearchOrchestrator:
    """Runs Planner -> Parallel Researchers -> Deterministic Memory -> Writer -> Citation Gate."""

    def __init__(
        self,
        llm: TeamLLM,
        toolbox: ToolBox | None = None,
        budget: Budget | None = None,
        max_tasks: int = 4,
        writer_reserve: int = 4500,
        min_overlap: float = 0.3,
    ):
        self.llm = llm
        self.budget = budget or llm.budget
        self.toolbox = toolbox or build_default_toolbox(max_calls_per_agent=6)
        self.memory = Memory()
        self.max_tasks = max_tasks
        self.writer_reserve = writer_reserve
        self.min_overlap = min_overlap
        self.trace: list[dict] = []
        self._trace_lock = threading.Lock()

    def _log(self, event: str, **fields) -> None:
        entry = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "event": event,
            **fields,
        }
        with self._trace_lock:
            self.trace.append(entry)

    def _plan(self, topic: str) -> list[dict]:
        system = PLANNER_SYSTEM.format(max_tasks=self.max_tasks)
        user_msg = f"Topic: {topic}"

        for attempt in (1, 2):
            raw, tokens, elapsed = self.llm.complete("planner", system, user_msg)
            self._log("planner_call", attempt=attempt, tokens=tokens, elapsed_s=elapsed)
            try:
                tasks = parse_plan(raw, max_tasks=self.max_tasks, min_tasks=2)
                self._log("plan_ready", count=len(tasks), tasks=tasks)
                return tasks
            except PlanError as exc:
                self._log("plan_error", attempt=attempt, error=str(exc))
                if attempt == 2:
                    raise
                user_msg = f"Topic: {topic}\n\nYour previous reply failed validation: {exc}\nReturn valid JSON."
        raise PlanError("planner failed after retry")

    def _research_worker(self, envelope: dict) -> dict:
        task_id = envelope["task_id"]
        agent = f"researcher:{task_id}"
        question = envelope["question"]

        if self.budget.total_remaining() <= self.writer_reserve:
            self._log("research_halted_for_reserve", agent=agent, remaining=self.budget.total_remaining())
            return {"task_id": task_id, "status": "partial", "notes": []}

        # 1. Search via ToolBox
        search_res = self.toolbox.call(agent, "search", {"query": question, "limit": 3})
        self._log("tool_call", agent=agent, tool="search", ok=search_res["ok"], cached=search_res.get("cached", False))
        if not search_res["ok"] or not search_res["result"]:
            return {"task_id": task_id, "status": "partial", "notes": []}

        # 2. Read top 2 pages via ToolBox
        pages: list[dict] = []
        for hit in search_res["result"][:2]:
            read_res = self.toolbox.call(agent, "read", {"url": hit["url"], "max_chars": 3500})
            self._log("tool_call", agent=agent, tool="read", url=hit["url"], ok=read_res["ok"], cached=read_res.get("cached", False))
            if read_res["ok"] and read_res["result"].get("text"):
                pages.append(read_res["result"])

        if not pages:
            return {"task_id": task_id, "status": "partial", "notes": []}

        if self.budget.total_remaining() <= self.writer_reserve:
            self._log("research_halted_for_reserve", agent=agent, remaining=self.budget.total_remaining())
            return {"task_id": task_id, "status": "partial", "notes": []}

        # 3. Ask researcher LLM to extract verbatim-quoted notes
        pages_blob = "\n\n".join(
            f"PAGE {i}\nTitle: {p['title']}\nURL: {p['url']}\nText: {p['text']}"
            for i, p in enumerate(pages, start=1)
        )
        feedback_block = f"\n\nPREVIOUS ATTEMPT FEEDBACK: {envelope['feedback']}" if envelope.get("feedback") else ""
        user_msg = f"Sub-question ({task_id}): {question}{feedback_block}\n\n{pages_blob}"

        try:
            raw, tokens, elapsed = self.llm.complete(
                agent, RESEARCHER_SYSTEM.format(task_id=task_id), user_msg
            )
            self._log("researcher_call", agent=agent, tokens=tokens, elapsed_s=elapsed)
        except BudgetExceeded as exc:
            self._log("budget_exceeded", agent=agent, scope=exc.scope)
            return {"task_id": task_id, "status": "partial", "notes": []}

        try:
            parsed = extract_json(raw)
        except ValueError as exc:
            self._log("researcher_invalid_json", agent=agent, error=str(exc))
            return {"task_id": task_id, "status": "invalid_json", "notes": []}
        if not isinstance(parsed, dict):
            return {"task_id": task_id, "status": "invalid_json", "notes": []}

        # 4. Quote-in-page verification gate before returning notes
        verified_notes = []
        all_page_text = " ".join(p["text"] for p in pages)
        for note in parsed.get("notes", []):
            if not isinstance(note, dict):
                continue
            quote = note.get("quote", "")
            if isinstance(quote, str) and quote_in_page(quote, all_page_text):
                note["task_id"] = task_id
                verified_notes.append(note)
            else:
                self._log("quote_rejected", agent=agent, quote=str(quote)[:120])

        status = parsed.get("status", "done")
        if status == "done" and not verified_notes:
            status = "partial"

        return {
            "task_id": task_id,
            "status": status,
            "notes": verified_notes,
        }

    def _write_and_verify(self, topic: str) -> tuple[str, dict, dict | None, list[dict]]:
        sources_map = self.memory.sources_for_checker()
        notes_text = "\n".join(
            f'- [{n["source"]}] ({n["task_id"]}) Claim: {n["claim"]} | Quote: "{n["quote"]}"'
            for n in self.memory.notes
        )
        user_msg = f"Topic: {topic}\n\nVerified Notes:\n{notes_text}"

        draft, tokens, elapsed = self.llm.complete("writer", WRITER_SYSTEM, user_msg, temperature=0.2)
        self._log("writer_call", pass_num=1, tokens=tokens, elapsed_s=elapsed)

        first_check = check_report(draft, sources_map, min_overlap=self.min_overlap)
        self._log("citation_check", pass_num=1, ok=first_check["ok"], counts=first_check["counts"])

        if first_check["ok"]:
            return draft, first_check, first_check, []

        # Single targeted revision pass
        brief = build_revision_brief(first_check)
        rev_prompt = (
            f"Topic: {topic}\n\nVerified Notes:\n{notes_text}\n\n"
            f"Previous Draft:\n{draft}\n\nRevision Brief:\n{brief}"
        )
        try:
            revised, rev_tokens, rev_elapsed = self.llm.complete("writer", WRITER_SYSTEM, rev_prompt, temperature=0.1)
            self._log("writer_call", pass_num=2, tokens=rev_tokens, elapsed_s=rev_elapsed)
            second_check = check_report(revised, sources_map, min_overlap=self.min_overlap)
            self._log("citation_check", pass_num=2, ok=second_check["ok"], counts=second_check["counts"])
        except BudgetExceeded as exc:
            self._log("budget_exceeded", agent="writer", scope=exc.scope)
            revised, second_check = draft, first_check

        # Strip any sentences that still fail
        final_report, removed = strip_failed_sentences(revised, second_check)
        final_check = check_report(final_report, sources_map, min_overlap=self.min_overlap)
        self._log("final_gate", ok=final_check["ok"], removed_count=len(removed), counts=final_check["counts"])
        return final_report, final_check, first_check, removed

    def run(self, topic: str) -> dict:
        run_id = uuid.uuid4().hex[:10]
        t0 = time.perf_counter()
        self._log("run_start", run_id=run_id, topic=topic)

        tasks = self._plan(topic)
        envelopes = [{"task_id": t["id"], "question": t["question"], "why": t["why"]} for t in tasks]

        # Run researchers in parallel, collect in task order for deterministic source IDs
        with ThreadPoolExecutor(max_workers=min(4, len(envelopes))) as pool:
            futures = [pool.submit(handoff, env, self._research_worker, 1) for env in envelopes]
            task_results = [f.result() for f in futures]

        for res in task_results:
            self._log("handoff_done", task_id=res["task_id"], status=res["status"], attempts=res["attempts"], error=res["error"])
            for note in res["notes"]:
                note_id = self.memory.add({**note, "task_id": res["task_id"]})
                self._log("memory_add", task_id=res["task_id"], note_id=note_id)

        if not self.memory.notes:
            report = f"## No Verified Evidence Found\n\nNo verifiable quotes could be extracted for **{topic}**."
            final_check = check_report(report, {}, min_overlap=self.min_overlap)
            first_check = final_check
            removed = []
        else:
            report, final_check, first_check, removed = self._write_and_verify(topic)

        elapsed = round(time.perf_counter() - t0, 2)
        self._log("run_complete", run_id=run_id, elapsed_s=elapsed, ok=final_check["ok"])

        return {
            "run_id": run_id,
            "mode": "live",
            "topic": topic,
            "elapsed_s": elapsed,
            "tasks": tasks,
            "task_results": task_results,
            "report": report,
            "verification": final_check,
            "first_draft_verification": first_check,
            "removed_sentences": removed,
            "sources": self.memory.sources_for_checker(),
            "source_list": self.memory.source_list(),
            "notes": self.memory.notes,
            "budget": self.budget.summary(),
            "budget_total": self.budget.total,
            "toolbox": {
                "calls": dict(self.toolbox.calls),
                "cache_hits": self.toolbox.hits,
            },
            "trace": self.trace,
        }


def build_demo_runs() -> dict[str, dict]:
    """Generate instant, zero-API-key demo runs processed through the real Memory, Budget, and check_report."""
    demos = {}

    # Demo 1: Solid-State Batteries
    mem1 = Memory()
    tasks1 = [
        {"id": "T1", "question": "How do solid-state batteries improve EV energy density and charging speed?", "why": "Core performance gains over lithium-ion"},
        {"id": "T2", "question": "What manufacturing and dendrite challenges delay mass adoption?", "why": "Key engineering bottlenecks"},
        {"id": "T3", "question": "Which automakers target solid-state commercialization between 2027 and 2030?", "why": "Industry rollout timeline"},
    ]
    sample_notes1 = [
        {
            "task_id": "T1",
            "claim": "Solid-state cells replace flammable liquid electrolytes with ceramic or sulfide solids, enabling lithium-metal anodes and higher gravimetric energy density.",
            "quote": "Replacing liquid electrolytes with solid ceramic or sulfide conductors enables lithium-metal anodes and energy densities above 400 Wh/kg.",
            "url": "https://www.energy.gov/eere/vehicles/solid-state-batteries?utm_source=demo#overview",
            "title": "U.S. DOE — Solid-State Battery Overview",
        },
        {
            "task_id": "T1",
            "claim": "Fast-charging prototypes reach 10% to 80% state of charge in roughly 10 to 15 minutes.",
            "quote": "Laboratory solid-state prototypes have demonstrated 10 to 80 percent fast charging in 10 to 15 minutes with reduced thermal runaway risk.",
            "url": "https://energy.gov/eere/vehicles/solid-state-batteries/",
            "title": "U.S. DOE — Solid-State Battery Overview",
        },
        {
            "task_id": "T2",
            "claim": "Lithium dendrite growth along grain boundaries can short-circuit cells under high current densities.",
            "quote": "Lithium dendrites propagating through microscopic grain boundaries remain a primary cause of internal short circuits during rapid charging.",
            "url": "https://www.nature.com/articles/solid-state-dendrites-review?ref=home",
            "title": "Nature Energy — Dendrite Mechanics in Solid Electrolytes",
        },
        {
            "task_id": "T2",
            "claim": "Sulfide electrolytes react with ambient moisture, requiring dry-room assembly that increases pack cost.",
            "quote": "Sulfide-based solid electrolytes degrade upon moisture exposure and require ultra-dry manufacturing rooms, raising initial cell production costs.",
            "url": "https://nature.com/articles/solid-state-dendrites-review#manufacturing",
            "title": "Nature Energy — Dendrite Mechanics in Solid Electrolytes",
        },
        {
            "task_id": "T3",
            "claim": "Toyota and QuantumScape target limited commercial EV deployment starting around 2027–2028.",
            "quote": "Major automakers including Toyota and cell developer QuantumScape target initial commercial EV vehicle integration between 2027 and 2028.",
            "url": "https://www.iea.org/reports/global-ev-outlook-battery-tech?utm_medium=social",
            "title": "IEA — Global EV Battery Technology Roadmap",
        },
    ]
    for n in sample_notes1:
        mem1.add(n)

    b1 = Budget(total_tokens=20000, per_role={"researcher": 5000, "writer": 6000}, max_calls=12)
    b1.charge("planner", 640)
    b1.charge("researcher:T1", 2180)
    b1.charge("researcher:T2", 2410)
    b1.charge("researcher:T3", 1790)
    b1.charge("writer", 1920)

    report1 = (
        "## Performance & Safety Advantages\n\n"
        "Replacing liquid electrolytes with solid ceramic or sulfide conductors enables lithium-metal anodes and energy densities above 400 Wh/kg [S1]. "
        "Laboratory solid-state prototypes also demonstrate 10 to 80 percent fast charging in 10 to 15 minutes with lower thermal runaway risk [S1].\n\n"
        "## Engineering & Manufacturing Bottlenecks\n\n"
        "Lithium dendrites propagating through microscopic grain boundaries remain a primary cause of internal short circuits during rapid charging [S2]. "
        "In addition, sulfide-based solid electrolytes degrade upon moisture exposure and require ultra-dry manufacturing rooms, which raises initial cell production costs [S2].\n\n"
        "## Commercialization Timeline\n\n"
        "Major automakers including Toyota and cell developer QuantumScape target initial commercial EV integration between 2027 and 2028 [S3]."
    )
    sources1 = mem1.sources_for_checker()
    check1 = check_report(report1, sources1, min_overlap=0.3)

    demos["solid-state-ev"] = {
        "run_id": "demo-ev-01",
        "mode": "demo",
        "topic": "Solid-State Batteries for Electric Vehicles: Progress & Bottlenecks",
        "elapsed_s": 3.42,
        "tasks": tasks1,
        "task_results": [
            {"task_id": "T1", "status": "done", "attempts": 1, "error": None},
            {"task_id": "T2", "status": "done", "attempts": 1, "error": None},
            {"task_id": "T3", "status": "done", "attempts": 1, "error": None},
        ],
        "report": report1,
        "verification": check1,
        "first_draft_verification": check1,
        "removed_sentences": [],
        "sources": sources1,
        "source_list": mem1.source_list(),
        "notes": mem1.notes,
        "budget": b1.summary(),
        "budget_total": b1.total,
        "toolbox": {
            "calls": {"researcher:T1": 3, "researcher:T2": 3, "researcher:T3": 2},
            "cache_hits": 2,
        },
        "trace": [
            {"ts": "2026-12-04T11:00:01Z", "event": "run_start", "run_id": "demo-ev-01", "topic": "Solid-State Batteries for Electric Vehicles"},
            {"ts": "2026-12-04T11:00:02Z", "event": "plan_ready", "count": 3},
            {"ts": "2026-12-04T11:00:02Z", "event": "tool_call", "agent": "researcher:T1", "tool": "search", "ok": True, "cached": False},
            {"ts": "2026-12-04T11:00:03Z", "event": "tool_call", "agent": "researcher:T2", "tool": "read", "ok": True, "cached": True},
            {"ts": "2026-12-04T11:00:03Z", "event": "memory_dedup", "note": "Merged http/www/utm variants into S1 and S2"},
            {"ts": "2026-12-04T11:00:04Z", "event": "citation_check", "pass_num": 1, "ok": True, "counts": check1["counts"]},
        ],
    }

    # Demo 2: WebAssembly in Cloud Computing
    mem2 = Memory()
    tasks2 = [
        {"id": "T1", "question": "Why does WebAssembly achieve faster cold starts than Linux containers?", "why": "Startup latency comparison"},
        {"id": "T2", "question": "How does WASI Preview 2 standardize server-side WebAssembly components?", "why": "Ecosystem interoperability"},
    ]
    sample_notes2 = [
        {
            "task_id": "T1",
            "claim": "WebAssembly sandboxes instantiate in under a millisecond because they skip OS image boot and kernel namespace setup.",
            "quote": "WebAssembly sandboxes instantiate in sub-millisecond timescales without booting a guest kernel or unpacking container layers.",
            "url": "https://bytecodealliance.org/articles/wasm-cold-starts?utm_campaign=cloud",
            "title": "Bytecode Alliance — Sub-Millisecond Wasm Sandboxes",
        },
        {
            "task_id": "T2",
            "claim": "WASI 0.2 introduces the Component Model with typed WIT interfaces for cross-language composition.",
            "quote": "WASI 0.2 stabilizes the Component Model and WIT interface definitions so Rust, Python, and Go modules compose safely across language boundaries.",
            "url": "https://wasi.dev/roadmap#preview2",
            "title": "WASI.dev — WASI 0.2 Component Model",
        },
    ]
    for n in sample_notes2:
        mem2.add(n)

    b2 = Budget(total_tokens=16000, per_role={"researcher": 4500, "writer": 5000}, max_calls=10)
    b2.charge("planner", 510)
    b2.charge("researcher:T1", 1840)
    b2.charge("researcher:T2", 1960)
    b2.charge("writer", 1450)

    report2 = (
        "## Cold-Start Performance\n\n"
        "WebAssembly sandboxes instantiate in sub-millisecond timescales without booting a guest kernel or unpacking container layers [S1].\n\n"
        "## Component Interoperability\n\n"
        "WASI 0.2 stabilizes the Component Model and WIT interface definitions so Rust, Python, and Go modules compose safely across language boundaries [S2]."
    )
    sources2 = mem2.sources_for_checker()
    check2 = check_report(report2, sources2, min_overlap=0.3)

    demos["wasm-cloud"] = {
        "run_id": "demo-wasm-02",
        "mode": "demo",
        "topic": "WebAssembly (Wasm) & WASI 0.2 in Serverless Cloud Computing",
        "elapsed_s": 2.15,
        "tasks": tasks2,
        "task_results": [
            {"task_id": "T1", "status": "done", "attempts": 1, "error": None},
            {"task_id": "T2", "status": "done", "attempts": 1, "error": None},
        ],
        "report": report2,
        "verification": check2,
        "first_draft_verification": check2,
        "removed_sentences": [],
        "sources": sources2,
        "source_list": mem2.source_list(),
        "notes": mem2.notes,
        "budget": b2.summary(),
        "budget_total": b2.total,
        "toolbox": {
            "calls": {"researcher:T1": 2, "researcher:T2": 2},
            "cache_hits": 1,
        },
        "trace": [
            {"ts": "2026-12-04T11:05:01Z", "event": "run_start", "run_id": "demo-wasm-02", "topic": "WebAssembly & WASI 0.2"},
            {"ts": "2026-12-04T11:05:02Z", "event": "plan_ready", "count": 2},
            {"ts": "2026-12-04T11:05:03Z", "event": "citation_check", "pass_num": 1, "ok": True, "counts": check2["counts"]},
        ],
    }

    return demos
