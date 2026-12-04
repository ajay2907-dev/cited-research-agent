"""Module 4: Sentence-level citation grounding audit and revision helpers."""
import re

CITE = re.compile(r"\[S(\d+)\]")
WORD = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")
STOP = set("""a an the and or but if of to in on at by for with from as is are was were be been being it its
this that these those which who whom whose what when where why how than then so such not no nor only also
very can could may might must shall should will would do does did has have had having into over under
about after before between during through their there they them his her he she we our you your i
more most other some any each all both few many much one two three per via up down out off""".split())


def split_sentences(text: str) -> list[str]:
    """Sentences of the report body. Headings and blank lines are skipped, '- ' bullets count as sentences."""
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        line = re.sub(r"^[-*]\s+", "", line)
        for part in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", line):
            if part.strip():
                out.append(part.strip())
    return out


def content_words(text: str) -> set[str]:
    """Lower-case words that carry meaning: no stop words, no citation markers."""
    return {w for w in WORD.findall(CITE.sub(" ", text).lower()) if w not in STOP and len(w) > 1}


def overlap(sentence: str, quote: str) -> float:
    """Share of the sentence's content words that also appear in the quote, 0.0 to 1.0."""
    words = content_words(sentence)
    return len(words & content_words(quote)) / len(words) if words else 0.0


def check_report(report: str, sources: dict, min_overlap: float = 0.3) -> dict:
    """Check every sentence of `report` against the team's sources."""
    counts = {"ok": 0, "uncited": 0, "unknown_id": 0, "unsupported": 0}
    results = []

    for sent in split_sentences(report):
        seen: set[str] = set()
        ids: list[str] = []
        for match in CITE.finditer(sent):
            sid = f"S{match.group(1)}"
            if sid not in seen:
                seen.add(sid)
                ids.append(sid)

        if not ids:
            status = "uncited"
            support = 0.0
        elif any(sid not in sources for sid in ids):
            status = "unknown_id"
            support = 0.0
        else:
            best = 0.0
            for sid in ids:
                for quote in sources[sid].get("quotes", []):
                    score = overlap(sent, quote)
                    if score > best:
                        best = score
            support = round(best, 2)
            status = "ok" if best >= min_overlap else "unsupported"

        counts[status] += 1
        results.append({
            "text": sent,
            "ids": ids,
            "status": status,
            "support": support,
        })

    ok = len(results) > 0 and all(item["status"] == "ok" for item in results)
    return {"ok": ok, "sentences": results, "counts": counts}


def build_revision_brief(check: dict) -> str:
    """Build a targeted revision brief listing only failed sentences for the writer's single retry."""
    lines = ["Fix or remove the following sentences so every sentence cites a valid [S#] and stays faithful to its quote:"]
    for item in check.get("sentences", []):
        if item["status"] != "ok":
            lines.append(f"- [{item['status']}] (support={item['support']}): {item['text']}")
    return "\n".join(lines)


def strip_failed_sentences(report: str, check: dict) -> tuple[str, list[dict]]:
    """Remove any sentence that still failed after revision while preserving headings."""
    failed_texts = {s["text"] for s in check.get("sentences", []) if s["status"] != "ok"}
    removed = [s for s in check.get("sentences", []) if s["status"] != "ok"]
    if not failed_texts:
        return report, []

    kept_lines: list[str] = []
    for raw_line in report.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            kept_lines.append(raw_line)
            continue
        prefix_match = re.match(r"^([-*]\s+)", stripped)
        prefix = prefix_match.group(1) if prefix_match else ""
        body = stripped[len(prefix):]
        parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", body) if p.strip()]
        kept_parts = [p for p in parts if p not in failed_texts]
        if kept_parts:
            kept_lines.append(prefix + " ".join(kept_parts))

    cleaned = re.sub(r"\n{3,}", "\n\n", "\n".join(kept_lines)).strip()
    return cleaned, removed
