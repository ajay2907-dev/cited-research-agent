"""Module 3: URL canonicalization, quote verification, and shared research memory."""
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

TRACKING_PARAMS = {"fbclid", "gclid", "ref", "mc_cid", "mc_eid"}


def _norm_quote(q: str) -> str:
    return re.sub(r"\s+", " ", q).strip().casefold()


def quote_in_page(quote: str, page_text: str) -> bool:
    """Verify that a saved quote actually appears in the fetched page text."""
    nq = _norm_quote(quote)
    np = _norm_quote(page_text)
    return bool(nq) and nq in np


def canonical_url(url: str) -> str:
    """Normalize a URL so different spellings of the same page map to one key."""
    parts = urlsplit(url.strip())

    scheme = (parts.scheme or "https").lower()
    if scheme == "http":
        scheme = "https"

    netloc = parts.netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]

    path = parts.path.rstrip("/") or "/"

    kept_params = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in TRACKING_PARAMS
    ]
    kept_params.sort()
    query = urlencode(kept_params, doseq=True)

    return urlunsplit((scheme, netloc, path, query, ""))


class Memory:
    """Shared research memory storing deduplicated notes and canonicalized sources."""

    def __init__(self):
        self.notes: list[dict] = []
        self.sources: dict[str, dict] = {}
        self._seen_quotes: set[tuple[str, str]] = set()

    def add(self, note: dict) -> str | None:
        """Validate, deduplicate, and store a note. Returns 'N1'..'Nn' or None if dropped."""
        if not isinstance(note, dict):
            return None

        for field in ("claim", "quote", "url"):
            val = note.get(field)
            if not isinstance(val, str) or not val.strip():
                return None

        raw_url = note["url"].strip()
        canon = canonical_url(raw_url)
        norm_q = _norm_quote(note["quote"])

        if (canon, norm_q) in self._seen_quotes:
            return None

        source = self.sources.get(canon)
        if source is None:
            src_id = f"S{len(self.sources) + 1}"
            raw_title = note.get("title")
            title = (
                raw_title.strip()
                if isinstance(raw_title, str) and raw_title.strip()
                else raw_url
            )
            source = {"id": src_id, "url": raw_url, "title": title}
            self.sources[canon] = source
        else:
            src_id = source["id"]

        self._seen_quotes.add((canon, norm_q))
        note_id = f"N{len(self.notes) + 1}"
        stored = {**note, "id": note_id, "source": src_id}
        self.notes.append(stored)
        return note_id

    def notes_for(self, task_id: str) -> list[dict]:
        """Return all notes for `task_id` in the order they were added."""
        return [n for n in self.notes if n.get("task_id") == task_id]

    def source_list(self) -> list[dict]:
        """Return all stored sources ordered by source id ('S1', 'S2', ...)."""
        return sorted(self.sources.values(), key=lambda s: int(s["id"][1:]))

    def sources_for_checker(self) -> dict[str, dict]:
        """Build the {source_id: {'quotes': [...], 'url': ..., 'title': ...}} map for check_report."""
        by_id: dict[str, dict] = {}
        for src in self.source_list():
            by_id[src["id"]] = {
                "url": src["url"],
                "title": src["title"],
                "quotes": [],
            }
        for note in self.notes:
            sid = note["source"]
            if sid in by_id:
                by_id[sid]["quotes"].append(note["quote"])
        return by_id
