"""Module 2: Validated, cached, and capped ToolBox + live web search/read tools."""
import json
import re
import threading
import httpx
from bs4 import BeautifulSoup

TYPES = {"str": str, "int": int}


class ToolBox:
    """Shared tool registry with argument validation, cross-agent caching, and per-agent call caps."""

    def __init__(self, tools: dict, max_calls_per_agent: int = 8):
        self.tools = tools
        self.max_calls = max_calls_per_agent
        self.cache: dict[str, object] = {}
        self.calls: dict[str, int] = {}
        self.hits = 0
        self._lock = threading.Lock()

    def call(self, agent: str, name: str, args) -> dict:
        if name not in self.tools:
            available = ", ".join(sorted(self.tools))
            return {"ok": False, "error": f"unknown tool '{name}'; available: {available}"}

        if not isinstance(args, dict):
            return {"ok": False, "error": "args must be a dict"}

        params: dict[str, str] = self.tools[name].get("params", {})

        for param, spec in params.items():
            optional = spec.endswith("?")
            if not optional and (param not in args or args[param] is None):
                return {"ok": False, "error": f"missing required argument '{param}'"}

        for key, val in args.items():
            if key not in params:
                return {"ok": False, "error": f"unexpected argument '{key}'"}
            spec = params[key]
            optional = spec.endswith("?")
            if val is None and optional:
                continue
            type_name = spec[:-1] if optional else spec
            expected_type = TYPES[type_name]
            if type_name == "int" and isinstance(val, bool):
                return {"ok": False, "error": f"argument '{key}' must be int, not bool"}
            if not isinstance(val, expected_type):
                return {"ok": False, "error": f"argument '{key}' must be {type_name}"}

        cache_key = f"{name}:{json.dumps(args, sort_keys=True)}"
        with self._lock:
            if cache_key in self.cache:
                self.hits += 1
                return {"ok": True, "result": self.cache[cache_key], "cached": True}

            used = self.calls.get(agent, 0)
            if used >= self.max_calls:
                return {"ok": False, "error": f"call limit reached ({self.max_calls}) for {agent}"}

            self.calls[agent] = used + 1

        fn = self.tools[name]["fn"]
        try:
            result = fn(**args)
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

        with self._lock:
            self.cache[cache_key] = result
        return {"ok": True, "result": result, "cached": False}


def web_search(query: str, limit: int = 4) -> list[dict]:
    """Search the web via DuckDuckGo (no API key required)."""
    limit = max(1, min(limit, 8))
    try:
        from duckduckgo_search import DDGS
        results = []
        with DDGS() as ddgs:
            for item in ddgs.text(query, max_results=limit):
                url = item.get("href") or item.get("link") or ""
                if url.startswith(("http://", "https://")):
                    results.append({
                        "title": item.get("title", url),
                        "url": url,
                        "snippet": item.get("body", ""),
                    })
        return results
    except Exception as exc:
        raise RuntimeError(f"search failed: {exc}") from exc


def web_read(url: str, max_chars: int = 4500) -> dict:
    """Fetch a web page and extract clean readable text."""
    if not url.startswith(("http://", "https://")):
        raise ValueError("url must start with http:// or https://")
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; CitedResearchAgent/1.0)"
    }
    with httpx.Client(timeout=12.0, follow_redirects=True, headers=headers) as client:
        resp = client.get(url)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        for tag in soup(["script", "style", "noscript", "nav", "footer", "header"]):
            tag.decompose()
        title = soup.title.string.strip() if soup.title and soup.title.string else url
        text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True)).strip()
        return {
            "url": str(resp.url),
            "title": title[:180],
            "text": text[:max_chars],
        }


def build_default_toolbox(max_calls_per_agent: int = 6) -> ToolBox:
    """Create a ToolBox wired with live search and read tools."""
    return ToolBox(
        tools={
            "search": {
                "fn": web_search,
                "params": {"query": "str", "limit": "int?"},
            },
            "read": {
                "fn": web_read,
                "params": {"url": "str", "max_chars": "int?"},
            },
        },
        max_calls_per_agent=max_calls_per_agent,
    )
