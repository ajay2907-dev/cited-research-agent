let currentRun = null;
let selectedSentenceIdx = null;
let activeSourceFilter = null;

async function safeJson(res) {
  const text = await res.text();
  if (!text) return {};
  try {
    return JSON.parse(text);
  } catch {
    return { detail: text.slice(0, 300) };
  }
}

function showToast(message, type = "ok") {
  const container = document.getElementById("toastContainer");
  if (!container) return;

  const styles = {
    ok: "bg-slate-900/95 border-emerald-500/45 text-emerald-200 shadow-emerald-950/50",
    info: "bg-slate-900/95 border-indigo-500/45 text-indigo-200 shadow-indigo-950/50",
    error: "bg-slate-900/95 border-rose-500/45 text-rose-200 shadow-rose-950/50",
  };
  const dots = {
    ok: "bg-emerald-400",
    info: "bg-indigo-400",
    error: "bg-rose-400",
  };

  const toast = document.createElement("div");
  toast.className = `pointer-events-auto flex items-center gap-2.5 px-4 py-3 rounded-xl border backdrop-blur-xl shadow-xl text-xs font-medium animate-fade-in transition-all duration-300 ${styles[type] || styles.info}`;
  toast.innerHTML = `
    <span class="h-2 w-2 rounded-full shrink-0 ${dots[type] || dots.info}"></span>
    <span class="leading-snug">${escapeHtml(message)}</span>
  `;
  container.appendChild(toast);

  setTimeout(() => {
    toast.style.opacity = "0";
    toast.style.transform = "translateY(6px)";
    setTimeout(() => toast.remove(), 280);
  }, 2800);
}

async function checkHealth() {
  const badge = document.getElementById("healthBadge");
  try {
    const res = await fetch("/api/health");
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await safeJson(res);
    if (data.llm_configured) {
      badge.innerHTML = `<span class="h-2 w-2 rounded-full bg-emerald-400"></span><span>Live LLM Ready (${escapeHtml(data.model)})</span>`;
      badge.className = "inline-flex items-center gap-2 text-xs px-3 py-1.5 rounded-full bg-emerald-500/15 text-emerald-200 border border-emerald-500/35";
    } else {
      badge.innerHTML = `<span class="h-2 w-2 rounded-full bg-amber-400"></span><span>Demo Mode Ready (Set LLM_API_KEY for Live Web Research)</span>`;
      badge.className = "inline-flex items-center gap-2 text-xs px-3 py-1.5 rounded-full bg-amber-500/15 text-amber-200 border border-amber-500/35";
    }
  } catch {
    badge.innerHTML = `<span class="h-2 w-2 rounded-full bg-rose-400"></span><span>Server Offline</span>`;
    badge.className = "inline-flex items-center gap-2 text-xs px-3 py-1.5 rounded-full bg-rose-500/15 text-rose-200 border border-rose-500/35";
  }
}

function setBanner(msg, type = "info") {
  const el = document.getElementById("statusBanner");
  el.textContent = msg;
  el.classList.remove("hidden");
  const styles = {
    info: "bg-indigo-500/15 border-indigo-400/35 text-indigo-200",
    error: "bg-rose-500/15 border-rose-400/35 text-rose-200",
    ok: "bg-emerald-500/15 border-emerald-400/35 text-emerald-200",
  };
  el.className = `text-xs px-4 py-2.5 rounded-xl border ${styles[type] || styles.info}`;
}

function setLoadingState(isLoading) {
  const skeleton = document.getElementById("loadingSkeleton");
  const results = document.getElementById("resultsContainer");
  const btn = document.getElementById("runBtn");
  const spinner = document.getElementById("runSpinner");
  const label = document.getElementById("runBtnLabel");

  btn.disabled = isLoading;
  spinner.classList.toggle("hidden", !isLoading);
  label.textContent = isLoading ? "Researching..." : "Run Team";

  if (isLoading) {
    results.classList.add("hidden");
    skeleton.classList.remove("hidden");
  } else {
    skeleton.classList.add("hidden");
    if (currentRun) {
      results.classList.remove("hidden");
    }
  }
}

function buildMarkdownReport(run) {
  const refs = (run.source_list || [])
    .map((s) => `- [${s.id}] **${s.title}** — ${s.url}`)
    .join("\n");
  return [
    `# ${run.topic}`,
    "",
    `> Run ID: \`${run.run_id}\` | Mode: \`${run.mode}\` | Gate: ${run.verification?.ok ? "PASSED" : "FLAGGED"}`,
    "",
    run.report || "",
    refs ? `\n## Canonical Sources\n\n${refs}` : "",
  ].join("\n").trim() + "\n";
}

async function copyReport() {
  if (!currentRun || !currentRun.report) return;
  const label = document.getElementById("copyReportLabel");
  const btn = document.getElementById("copyReportBtn");
  const fullMarkdown = buildMarkdownReport(currentRun);

  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(fullMarkdown);
    } else {
      const ta = document.createElement("textarea");
      ta.value = fullMarkdown;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      document.body.removeChild(ta);
    }
    label.textContent = "Copied!";
    btn.className = "inline-flex items-center gap-1.5 text-xs font-medium px-3 py-1.5 rounded-lg bg-emerald-500/20 text-emerald-200 border border-emerald-400/45 transition";
    showToast("Copied Markdown report & citations to clipboard", "ok");
    setTimeout(() => {
      label.textContent = "Copy Markdown";
      btn.className = "inline-flex items-center gap-1.5 text-xs font-medium px-3 py-1.5 rounded-lg bg-slate-800/90 hover:bg-slate-700/90 text-slate-200 border border-slate-700/90 transition";
    }, 2000);
  } catch (err) {
    showToast(`Clipboard copy failed: ${err.message}`, "error");
  }
}

function exportReport() {
  if (!currentRun || !currentRun.report) return;
  const markdown = buildMarkdownReport(currentRun);
  const slug = (currentRun.topic || currentRun.run_id || "report")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "")
    .slice(0, 48);
  const filename = `veriresearch-${slug || currentRun.run_id}.md`;

  const blob = new Blob([markdown], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  setTimeout(() => URL.revokeObjectURL(url), 1000);

  showToast(`Exported report as ${filename}`, "ok");
}

async function loadDemo(key) {
  setBanner("Loading verified demo run...", "info");
  try {
    const res = await fetch(`/api/demos/${encodeURIComponent(key)}`);
    const data = await safeJson(res);
    if (!res.ok) {
      setBanner(data.detail || `Failed to load demo '${key}' (HTTP ${res.status}).`, "error");
      showToast(data.detail || "Failed to load demo run", "error");
      return;
    }
    document.getElementById("topicInput").value = data.topic || "";
    renderRun(data);
    setBanner(`Loaded instant demo run (${data.run_id}) — verified live through Memory, Budget & check_report.`, "ok");
  } catch (err) {
    setBanner(`Could not load demo: ${err.message}`, "error");
    showToast(`Demo load error: ${err.message}`, "error");
  }
}

document.getElementById("researchForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const topic = document.getElementById("topicInput").value.trim();
  if (topic.length < 3) {
    setBanner("Please enter a research topic with at least 3 characters.", "error");
    showToast("Topic must be at least 3 characters", "error");
    return;
  }
  const max_tasks = parseInt(document.getElementById("maxTasks").value, 10);
  const total_tokens = parseInt(document.getElementById("tokenBudget").value, 10);

  setLoadingState(true);
  setBanner("Planner decomposing topic -> parallel researchers fetching sources -> canonical memory -> citation gate auditing...", "info");

  try {
    const res = await fetch("/api/research", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ topic, max_tasks, total_tokens }),
    });
    const data = await safeJson(res);
    if (!res.ok) {
      setBanner(data.detail || `Research request failed (HTTP ${res.status}).`, "error");
      showToast(data.detail || "Research request failed", "error");
      return;
    }
    renderRun(data);
    setBanner(`Completed live run ${data.run_id} in ${data.elapsed_s}s.`, "ok");
    showToast(`Live research completed in ${data.elapsed_s}s`, "ok");
  } catch (err) {
    setBanner(`Network error: ${err.message}`, "error");
    showToast(`Network error: ${err.message}`, "error");
  } finally {
    setLoadingState(false);
  }
});

function highlightActiveSentence(idx) {
  selectedSentenceIdx = idx;
  document.querySelectorAll("[data-sent-idx]").forEach((el) => {
    const isSelected = Number(el.dataset.sentIdx) === idx;
    el.classList.toggle("bg-indigo-500/20", isSelected);
    el.classList.toggle("ring-1", isSelected);
    el.classList.toggle("ring-indigo-400/70", isSelected);
    el.classList.toggle("text-white", isSelected);
  });
}

function setSourceFilter(sid) {
  activeSourceFilter = sid;
  renderSources();
}

function focusSource(sid, event) {
  if (event) event.stopPropagation();
  if (!currentRun) return;

  activeSourceFilter = activeSourceFilter === sid ? null : sid;
  renderSources();

  const target = document.querySelector(`[data-source-id="${CSS.escape(sid)}"]`);
  if (target) {
    target.scrollIntoView({ behavior: "smooth", block: "nearest" });
    target.classList.remove("source-flash");
    void target.offsetWidth;
    target.classList.add("source-flash");
  }
  if (activeSourceFilter) {
    showToast(`Focused source [${sid}] in Canonical Memory`, "info");
  }
}

function renderSources() {
  if (!currentRun) return;
  const list = currentRun.source_list || [];
  const filterBar = document.getElementById("sourceFilterBar");
  const clearBtn = document.getElementById("clearSourceFilterBtn");
  const sourcesBox = document.getElementById("sourcesBox");

  clearBtn.classList.toggle("hidden", !activeSourceFilter);

  if (list.length > 0) {
    filterBar.innerHTML = [
      `<button type="button" onclick="setSourceFilter(null)" class="px-2 py-0.5 rounded-md font-mono border transition ${
        !activeSourceFilter
          ? "bg-indigo-500/25 text-indigo-200 border-indigo-400/50"
          : "bg-slate-950/70 text-slate-400 border-slate-800 hover:border-slate-600"
      }">All (${list.length})</button>`,
      ...list.map((src) => {
        const active = activeSourceFilter === src.id;
        return `<button type="button" onclick="setSourceFilter('${escapeAttr(src.id)}')" class="px-2 py-0.5 rounded-md font-mono border transition ${
          active
            ? "bg-indigo-500/25 text-indigo-200 border-indigo-400/50"
            : "bg-slate-950/70 text-slate-400 border-slate-800 hover:border-slate-600"
        }">[${escapeHtml(src.id)}]</button>`;
      }),
    ].join("");
  } else {
    filterBar.innerHTML = "";
  }

  const filtered = activeSourceFilter ? list.filter((s) => s.id === activeSourceFilter) : list;
  const sourcesMap = currentRun.sources || {};

  sourcesBox.innerHTML = filtered.map((src) => {
    const isFocused = activeSourceFilter === src.id;
    const quoteCount = (sourcesMap[src.id]?.quotes || []).length;
    return `
      <div
        data-source-id="${escapeAttr(src.id)}"
        class="p-3 rounded-xl bg-slate-950/80 border transition ${
          isFocused
            ? "border-indigo-400/60 ring-1 ring-indigo-400/35 bg-indigo-950/25"
            : "border-slate-800/90 hover:border-slate-700"
        }"
      >
        <div class="flex items-center justify-between gap-2">
          <span class="font-mono font-bold text-indigo-300">[${escapeHtml(src.id)}]</span>
          <span class="text-[10px] font-mono text-slate-500">${quoteCount} quote${quoteCount === 1 ? "" : "s"}</span>
        </div>
        <div class="text-slate-200 font-medium mt-0.5 leading-snug">${escapeHtml(src.title)}</div>
        <a href="${escapeAttr(src.url)}" target="_blank" rel="noopener noreferrer" class="block text-[11px] font-mono text-indigo-400 hover:text-indigo-300 hover:underline truncate mt-1">
          ${escapeHtml(src.url)}
        </a>
      </div>
    `;
  }).join("") || "<p class='text-slate-500'>No canonical sources captured.</p>";
}

function inspectSentence(idx) {
  if (!currentRun) return;
  const sentences = currentRun.verification?.sentences || [];
  const sent = sentences[idx];
  const box = document.getElementById("inspectorBox");
  const numEl = document.getElementById("inspectorSentenceNum");
  if (!sent) return;

  highlightActiveSentence(idx);
  numEl.textContent = `Sentence ${idx + 1} / ${sentences.length}`;

  const statusMeta = {
    ok: { label: "VERIFIED", cls: "text-emerald-200 bg-emerald-500/20 border-emerald-400/40" },
    uncited: { label: "UNCITED", cls: "text-rose-200 bg-rose-500/20 border-rose-400/40" },
    unknown_id: { label: "UNKNOWN ID", cls: "text-rose-200 bg-rose-500/20 border-rose-400/40" },
    unsupported: { label: "UNSUPPORTED", cls: "text-amber-200 bg-amber-500/20 border-amber-400/40" },
  };
  const meta = statusMeta[sent.status] || { label: sent.status.toUpperCase(), cls: "text-slate-300 bg-slate-800 border-slate-700" };
  const overlapPct = Math.round((sent.support || 0) * 100);
  const overlapBarColor = sent.status === "ok" ? "bg-emerald-400" : sent.status === "unsupported" ? "bg-amber-400" : "bg-rose-400";

  let quotesHtml = "";
  for (const sid of sent.ids || []) {
    const src = (currentRun.sources || {})[sid];
    if (!src) {
      quotesHtml += `
        <div class="p-3 rounded-xl bg-rose-500/10 border border-rose-500/35 text-rose-200">
          Citation <strong class="font-mono">[${escapeHtml(sid)}]</strong> does not exist in canonical memory.
        </div>
      `;
      continue;
    }
    quotesHtml += `
      <div class="p-3 rounded-xl bg-slate-950/85 border border-slate-800/90 space-y-2">
        <div class="flex items-start justify-between gap-2">
          <button
            type="button"
            onclick="focusSource('${escapeAttr(sid)}', event)"
            class="text-left font-semibold text-indigo-300 hover:text-indigo-200 transition"
            title="Filter and scroll to [${escapeAttr(sid)}] in Canonical Sources"
          >
            <span class="font-mono">[${escapeHtml(sid)}]</span> ${escapeHtml(src.title)}
          </button>
        </div>
        <a href="${escapeAttr(src.url)}" target="_blank" rel="noopener noreferrer" class="text-[11px] font-mono text-sky-400 hover:underline break-all block">
          ${escapeHtml(src.url)}
        </a>
        ${(src.quotes || []).map((q) => `<blockquote class="border-l-2 border-indigo-400/70 pl-2.5 text-slate-300 italic leading-relaxed">"${escapeHtml(q)}"</blockquote>`).join("")}
      </div>
    `;
  }

  box.innerHTML = `
    <div class="flex items-center justify-between gap-2">
      <span class="px-2.5 py-0.5 rounded-full font-semibold font-mono text-[11px] border ${meta.cls}">${meta.label}</span>
      <span class="text-slate-300 font-mono text-[11px]">lexical overlap: ${overlapPct}%</span>
    </div>
    <div class="w-full bg-slate-800/90 rounded-full h-1.5 overflow-hidden">
      <div class="${overlapBarColor} h-1.5 rounded-full transition-all duration-300" style="width:${Math.min(100, overlapPct)}%"></div>
    </div>
    <p class="text-slate-100 bg-slate-950/85 p-3 rounded-xl border border-slate-800/90 leading-relaxed">${escapeHtml(sent.text)}</p>
    <div class="space-y-2">${quotesHtml || "<p class='text-slate-500'>No matching source quotes.</p>"}</div>
  `;
}

function renderPipelineStepper(data) {
  const tasks = data.tasks || [];
  const taskResults = data.task_results || [];
  const sources = data.source_list || [];
  const notes = data.notes || [];
  const v = data.verification || { ok: false, sentences: [], counts: {} };
  const removed = data.removed_sentences || [];

  const statusCounts = { done: 0, partial: 0, failed: 0 };
  for (const tr of taskResults) {
    if (tr.status === "done") statusCounts.done += 1;
    else if (tr.status === "partial") statusCounts.partial += 1;
    else statusCounts.failed += 1;
  }

  const researcherAllOk = statusCounts.failed === 0 && statusCounts.done > 0;
  const stages = [
    {
      step: "01",
      title: "Planner",
      ok: tasks.length > 0,
      badge: `${tasks.length} sub-tasks`,
      detail: tasks.map((t) => t.id).join(" · ") || "No tasks",
      tone: tasks.length > 0 ? "emerald" : "rose",
    },
    {
      step: "02",
      title: "Parallel Researchers",
      ok: researcherAllOk,
      badge: `${statusCounts.done} done${statusCounts.partial ? ` · ${statusCounts.partial} partial` : ""}${statusCounts.failed ? ` · ${statusCounts.failed} failed` : ""}`,
      detail: `${data.toolbox?.cache_hits || 0} cache hit${(data.toolbox?.cache_hits || 0) === 1 ? "" : "s"}`,
      tone: statusCounts.failed > 0 ? "rose" : statusCounts.partial > 0 ? "amber" : "emerald",
    },
    {
      step: "03",
      title: "Canonical Memory",
      ok: sources.length > 0,
      badge: `${sources.length} source${sources.length === 1 ? "" : "s"}`,
      detail: `${notes.length} verified verbatim note${notes.length === 1 ? "" : "s"}`,
      tone: sources.length > 0 ? "emerald" : "amber",
    },
    {
      step: "04",
      title: "Citation Gate",
      ok: Boolean(v.ok),
      badge: v.ok ? `PASSED (${v.counts?.ok || 0}/${v.sentences?.length || 0})` : `FLAGGED (${v.counts?.ok || 0}/${v.sentences?.length || 0})`,
      detail: removed.length > 0 ? `${removed.length} sentence${removed.length === 1 ? "" : "s"} stripped` : "0 sentences stripped",
      tone: v.ok && removed.length === 0 ? "emerald" : v.ok ? "amber" : "rose",
    },
  ];

  const toneClasses = {
    emerald: {
      border: "border-emerald-500/30 bg-emerald-500/[0.06]",
      icon: "bg-emerald-500/20 text-emerald-300 border-emerald-400/40",
      badge: "text-emerald-300",
    },
    amber: {
      border: "border-amber-500/35 bg-amber-500/[0.07]",
      icon: "bg-amber-500/20 text-amber-300 border-amber-400/40",
      badge: "text-amber-300",
    },
    rose: {
      border: "border-rose-500/35 bg-rose-500/[0.07]",
      icon: "bg-rose-500/20 text-rose-300 border-rose-400/40",
      badge: "text-rose-300",
    },
  };

  document.getElementById("pipelineModePill").textContent = `${(data.mode || "run").toUpperCase()} MODE`;
  document.getElementById("runMeta").textContent = `${data.run_id} • ${data.elapsed_s}s`;

  document.getElementById("pipelineStepper").innerHTML = stages.map((st, idx) => {
    const tc = toneClasses[st.tone] || toneClasses.emerald;
    const iconSvg = st.tone === "emerald"
      ? `<svg class="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"></polyline></svg>`
      : st.tone === "amber"
        ? `<svg class="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="9" x2="12" y2="13"></line><line x1="12" y1="17" x2="12.01" y2="17"></line></svg>`
        : `<svg class="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line></svg>`;

    return `
      <div class="relative p-3.5 rounded-xl border ${tc.border} transition">
        <div class="flex items-center justify-between gap-2 mb-1.5">
          <div class="flex items-center gap-2 min-w-0">
            <span class="h-6 w-6 rounded-lg border flex items-center justify-center shrink-0 ${tc.icon}">${iconSvg}</span>
            <span class="text-xs font-semibold text-white truncate">${st.title}</span>
          </div>
          <span class="text-[10px] font-mono text-slate-500">${st.step}${idx < 3 ? " →" : ""}</span>
        </div>
        <div class="text-xs font-mono font-medium ${tc.badge}">${escapeHtml(st.badge)}</div>
        <div class="text-[11px] text-slate-400 mt-0.5 truncate">${escapeHtml(st.detail)}</div>
      </div>
    `;
  }).join("");
}

function renderRun(data) {
  currentRun = data;
  selectedSentenceIdx = null;
  activeSourceFilter = null;

  document.getElementById("loadingSkeleton").classList.add("hidden");
  document.getElementById("resultsContainer").classList.remove("hidden");
  document.getElementById("reportTitle").textContent = data.topic;

  renderPipelineStepper(data);

  const v = data.verification || { ok: false, sentences: [], counts: { ok: 0, uncited: 0, unknown_id: 0, unsupported: 0 } };
  const counts = v.counts || { ok: 0, uncited: 0, unknown_id: 0, unsupported: 0 };
  const gateBadge = document.getElementById("gateBadge");
  if (v.ok) {
    gateBadge.textContent = `GATE PASSED • ${counts.ok}/${v.sentences.length} VERIFIED`;
    gateBadge.className = "text-xs font-semibold font-mono px-3 py-1 rounded-full bg-emerald-500/15 text-emerald-200 border border-emerald-400/40";
  } else {
    gateBadge.textContent = `GATE FLAGGED • ${counts.ok}/${v.sentences.length} OK`;
    gateBadge.className = "text-xs font-semibold font-mono px-3 py-1 rounded-full bg-amber-500/15 text-amber-200 border border-amber-400/40";
  }

  // Sentence-level verification summary pills
  const removed = data.removed_sentences || [];
  document.getElementById("verificationSummary").innerHTML = `
    <span class="px-2.5 py-0.5 rounded-full bg-emerald-500/15 text-emerald-200 border border-emerald-400/30 font-mono">✓ Verified: ${counts.ok || 0}</span>
    <span class="px-2.5 py-0.5 rounded-full bg-amber-500/15 text-amber-200 border border-amber-400/30 font-mono">⚠ Unsupported: ${counts.unsupported || 0}</span>
    <span class="px-2.5 py-0.5 rounded-full bg-rose-500/15 text-rose-200 border border-rose-400/30 font-mono">✗ Uncited: ${counts.uncited || 0}</span>
    <span class="px-2.5 py-0.5 rounded-full bg-rose-500/15 text-rose-200 border border-rose-400/30 font-mono">? Unknown ID: ${counts.unknown_id || 0}</span>
    ${removed.length > 0 ? `<span class="px-2.5 py-0.5 rounded-full bg-amber-500/20 text-amber-200 border border-amber-400/45 font-mono">✂ Stripped: ${removed.length}</span>` : ""}
  `;

  // Render report with clickable verified sentences & interactive [S#] source badges
  const reportBody = document.getElementById("reportBody");
  reportBody.innerHTML = "";

  for (const line of (data.report || "").split("\n")) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    if (/^#+/.test(trimmed)) {
      const h = document.createElement("h3");
      h.className = "text-base font-bold text-indigo-200 pt-2 tracking-tight";
      h.textContent = trimmed.replace(/^#+\s*/, "");
      reportBody.appendChild(h);
      continue;
    }

    const isBullet = /^[-*]\s+/.test(trimmed);
    const bodyText = isBullet ? trimmed.replace(/^[-*]\s+/, "") : trimmed;
    const p = document.createElement("p");
    p.className = isBullet ? "pl-4 border-l-2 border-indigo-500/40 space-x-1" : "space-x-1";

    const matching = v.sentences
      .map((s, idx) => ({ s, idx }))
      .filter(({ s }) => bodyText.includes(s.text));

    if (matching.length === 0) {
      p.textContent = bodyText;
    } else {
      matching.forEach(({ s, idx }) => {
        const span = document.createElement("span");
        span.dataset.sentIdx = String(idx);
        const statusUnderline = s.status === "ok"
          ? ""
          : s.status === "unsupported"
            ? "underline decoration-amber-400/70 decoration-dotted underline-offset-4"
            : "underline decoration-rose-400/70 decoration-wavy underline-offset-4";
        span.className = `cursor-pointer hover:bg-indigo-500/15 rounded-md px-1.5 py-0.5 transition duration-150 inline ${statusUnderline}`;
        span.onclick = () => inspectSentence(idx);

        const pillMeta = s.status === "ok"
          ? { cls: "text-emerald-200 bg-emerald-500/15 border-emerald-400/30", label: `✓ ${Math.round(s.support * 100)}%` }
          : s.status === "unsupported"
            ? { cls: "text-amber-200 bg-amber-500/15 border-amber-400/35", label: `⚠ ${Math.round(s.support * 100)}%` }
            : { cls: "text-rose-200 bg-rose-500/15 border-rose-400/35", label: `✗ ${s.status}` };

        const highlighted = escapeHtml(s.text).replace(
          /\[(S\d+)\]/g,
          `<button type="button" onclick="inspectSentence(${idx}); focusSource('$1', event)" title="Filter & scroll to source [$1]" class="inline-flex items-center px-1.5 py-0.2 mx-0.5 text-xs font-mono rounded-md bg-indigo-500/25 hover:bg-indigo-500/45 text-indigo-200 border border-indigo-400/45 transition cursor-pointer">[$1]</button>`
        );
        span.innerHTML = `${highlighted} <span class="inline-block px-1.5 py-0.2 text-[10px] font-mono rounded-md border ${pillMeta.cls}">${pillMeta.label}</span> `;
        p.appendChild(span);
      });
    }
    reportBody.appendChild(p);
  }

  // Removed sentences notice with details
  const removedNotice = document.getElementById("removedNotice");
  if (removed.length > 0) {
    removedNotice.classList.remove("hidden");
    const itemsHtml = removed
      .map((s) => `<li class="font-mono text-[11px] text-amber-100/90">• [${escapeHtml(s.status)}] ${escapeHtml(s.text)}</li>`)
      .join("");
    removedNotice.innerHTML = `
      <div class="font-semibold">Citation Gate stripped ${removed.length} unverified sentence${removed.length === 1 ? "" : "s"} after the revision pass:</div>
      <ul class="space-y-1">${itemsHtml}</ul>
    `;
  } else {
    removedNotice.classList.add("hidden");
    removedNotice.innerHTML = "";
  }

  // Planner sub-tasks with worker status badges
  const resultByTask = new Map((data.task_results || []).map((r) => [r.task_id, r]));
  const statusStyles = {
    done: "bg-emerald-500/15 text-emerald-200 border-emerald-400/40",
    partial: "bg-amber-500/15 text-amber-200 border-amber-400/40",
    failed: "bg-rose-500/15 text-rose-200 border-rose-400/40",
    invalid: "bg-rose-500/15 text-rose-200 border-rose-400/40",
  };
  const taskCounts = { done: 0, partial: 0, failed: 0 };
  (data.task_results || []).forEach((r) => {
    if (r.status === "done") taskCounts.done += 1;
    else if (r.status === "partial") taskCounts.partial += 1;
    else taskCounts.failed += 1;
  });
  document.getElementById("taskSummaryPills").innerHTML = `
    <span class="px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">${taskCounts.done} done</span>
    ${taskCounts.partial ? `<span class="px-2 py-0.5 rounded-full bg-amber-500/15 text-amber-300 border border-amber-500/30">${taskCounts.partial} partial</span>` : ""}
    ${taskCounts.failed ? `<span class="px-2 py-0.5 rounded-full bg-rose-500/15 text-rose-300 border border-rose-500/30">${taskCounts.failed} failed</span>` : ""}
  `;

  document.getElementById("tasksList").innerHTML = (data.tasks || []).map((t) => {
    const tr = resultByTask.get(t.id);
    const st = tr ? tr.status : "done";
    const attempts = tr && tr.attempts ? ` • ${tr.attempts}x` : "";
    const errText = tr && tr.error ? `<p class="text-[11px] font-mono text-rose-300 mt-1 break-words">${escapeHtml(tr.error)}</p>` : "";
    return `
      <div class="p-3.5 rounded-xl bg-slate-950/80 border border-slate-800/90 hover:border-slate-700 transition space-y-1.5">
        <div class="flex items-center justify-between gap-2">
          <span class="text-xs font-mono font-bold text-indigo-300">${escapeHtml(t.id)}</span>
          <span class="text-[10px] font-mono px-2 py-0.5 rounded-full border ${statusStyles[st] || "bg-slate-800 text-slate-300 border-slate-700"}">${escapeHtml(st)}${attempts}</span>
        </div>
        <p class="text-xs text-slate-100 font-medium leading-snug">${escapeHtml(t.question)}</p>
        ${t.why ? `<p class="text-[11px] text-slate-400 leading-snug">${escapeHtml(t.why)}</p>` : ""}
        ${errText}
      </div>
    `;
  }).join("");

  // Budget & ToolBox Telemetry
  const usedTokens = data.budget?.tokens || 0;
  const totalTokens = data.budget_total || 1;
  const remainingTokens = Math.max(0, totalTokens - usedTokens);
  const pct = Math.min(100, Math.round((usedTokens / totalTokens) * 100));
  const barColor = pct >= 85 ? "bg-rose-500" : pct >= 65 ? "bg-amber-400" : "bg-gradient-to-r from-emerald-400 to-sky-400";
  const pctTextColor = pct >= 85 ? "text-rose-300" : pct >= 65 ? "text-amber-300" : "text-emerald-300";

  const byAgentEntries = Object.entries(data.budget?.by_agent || {});
  const byAgentRows = byAgentEntries.map(([ag, tok]) => {
    const agentPct = Math.min(100, Math.round((tok / Math.max(1, usedTokens)) * 100));
    return `
      <div class="space-y-1">
        <div class="flex justify-between gap-2 text-slate-300">
          <span class="font-mono truncate">${escapeHtml(ag)}</span>
          <span class="font-mono shrink-0 text-slate-400">${tok.toLocaleString()} tok (${agentPct}%)</span>
        </div>
        <div class="w-full bg-slate-800/90 rounded-full h-1.5 overflow-hidden">
          <div class="bg-indigo-400/85 h-1.5 rounded-full" style="width:${agentPct}%"></div>
        </div>
      </div>
    `;
  }).join("");

  document.getElementById("telemetryBox").innerHTML = `
    <div class="space-y-1.5">
      <div class="flex justify-between items-baseline text-slate-300">
        <span>Token Budget</span>
        <span class="font-mono ${pctTextColor}">${usedTokens.toLocaleString()} / ${totalTokens.toLocaleString()} (${pct}%)</span>
      </div>
      <div class="w-full bg-slate-800/90 rounded-full h-2.5 overflow-hidden">
        <div class="${barColor} h-2.5 rounded-full transition-all duration-300" style="width:${pct}%"></div>
      </div>
      <div class="flex justify-between text-[11px] text-slate-400 font-mono">
        <span>Remaining: ${remainingTokens.toLocaleString()} tok</span>
        <span>Elapsed: ${data.elapsed_s}s</span>
      </div>
    </div>
    <div class="grid grid-cols-2 gap-2.5 pt-1">
      <div class="p-3 rounded-xl bg-slate-950/80 border border-slate-800/90">
        <div class="text-slate-400 text-[11px]">Model Calls</div>
        <div class="text-base font-bold text-white font-mono mt-0.5">${data.budget?.calls || 0}</div>
      </div>
      <div class="p-3 rounded-xl bg-slate-950/80 border border-slate-800/90">
        <div class="text-slate-400 text-[11px]">Tool Cache Hits</div>
        <div class="text-base font-bold text-emerald-300 font-mono mt-0.5">${data.toolbox?.cache_hits || 0}</div>
      </div>
    </div>
    <div class="pt-2.5 border-t border-slate-800/80 space-y-2">
      <div class="text-slate-400 font-semibold text-[11px] uppercase tracking-wider">Per-Agent Breakdown</div>
      ${byAgentRows || "<p class='text-slate-500'>No agent token usage recorded.</p>"}
    </div>
  `;

  // Sources (with interactive filter pills)
  renderSources();

  // Trace
  document.getElementById("traceBox").textContent = (data.trace || []).map((e) => JSON.stringify(e)).join("\n");
  document.getElementById("traceDownload").href = `/api/trace/${encodeURIComponent(data.run_id)}`;

  if (v.sentences.length > 0) {
    inspectSentence(0);
  } else {
    document.getElementById("inspectorSentenceNum").textContent = "";
    document.getElementById("inspectorBox").innerHTML = "<p class='text-slate-500'>No sentences to inspect in this report.</p>";
  }
}

function escapeHtml(str) {
  return String(str).replace(/[&<>"']/g, (m) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
}
function escapeAttr(str) {
  return escapeHtml(str);
}

checkHealth();
loadDemo("solid-state-ev");
