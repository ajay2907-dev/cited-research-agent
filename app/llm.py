"""OpenAI-compatible LLM wrapper with Budget enforcement and TransientError translation."""
import os
import time
from openai import OpenAI, APIConnectionError, APITimeoutError, RateLimitError

from app.budget import Budget
from app.handoff import TransientError


class TeamLLM:
    """Shared LLM client enforcing Budget.check before calls and Budget.charge after."""

    def __init__(
        self,
        budget: Budget,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
    ):
        self.budget = budget
        raw_key = api_key if api_key is not None else os.getenv("LLM_API_KEY", "")
        cleaned_key = raw_key.strip()
        self.api_key = "" if cleaned_key in ("", "your_api_key_here") else cleaned_key
        self.base_url = base_url or os.getenv("LLM_BASE_URL", "").strip() or None
        self.model = model or os.getenv("LLM_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini"
        self._client = OpenAI(api_key=self.api_key, base_url=self.base_url) if self.api_key else None

    def complete(self, agent: str, system: str, user: str, temperature: float = 0.2) -> tuple[str, int, float]:
        """Run one chat completion. Returns (text, tokens_used, elapsed_seconds)."""
        if not self._client:
            raise RuntimeError("LLM_API_KEY is not configured. Use Demo Mode or set LLM_API_KEY.")

        self.budget.check(agent)
        t0 = time.perf_counter()
        try:
            resp = self._client.chat.completions.create(
                model=self.model,
                temperature=temperature,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            )
        except (RateLimitError, APITimeoutError, APIConnectionError, TimeoutError) as exc:
            raise TransientError(str(exc)) from exc

        elapsed = round(time.perf_counter() - t0, 3)
        text = (resp.choices[0].message.content or "").strip()
        tokens = 0
        if getattr(resp, "usage", None) and resp.usage.total_tokens is not None:
            tokens = int(resp.usage.total_tokens)
        else:
            tokens = max(1, (len(system) + len(user) + len(text)) // 4)

        self.budget.charge(agent, tokens)
        return text, tokens, elapsed
