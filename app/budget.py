"""Module 5: Run-level and per-agent token/call budget guardrails."""
import threading


class BudgetExceeded(Exception):
    """Raised by Budget.check. `scope` is "total", "calls" or "agent"; `agent` names who asked."""

    def __init__(self, scope: str, agent: str):
        super().__init__(f"{scope} budget exceeded ({agent})")
        self.scope = scope
        self.agent = agent


class Budget:
    """Tracks total tokens, total calls, and per-agent role caps."""

    def __init__(self, total_tokens: int, per_role: dict | None = None, max_calls: int | None = None):
        self.total = total_tokens
        self.per_role = dict(per_role or {})
        self.max_calls = max_calls
        self.used: dict[str, int] = {}
        self.used_total = 0
        self.calls = 0
        self._lock = threading.Lock()

    def _role_cap(self, agent: str) -> int | None:
        role = agent.split(":", 1)[0]
        return self.per_role.get(role)

    def check(self, agent: str) -> None:
        with self._lock:
            if self.used_total >= self.total:
                raise BudgetExceeded("total", agent)
            if self.max_calls is not None and self.calls >= self.max_calls:
                raise BudgetExceeded("calls", agent)
            cap = self._role_cap(agent)
            if cap is not None and self.used.get(agent, 0) >= cap:
                raise BudgetExceeded("agent", agent)

    def charge(self, agent: str, tokens: int) -> None:
        if isinstance(tokens, bool) or not isinstance(tokens, int) or tokens < 0:
            raise ValueError(f"tokens must be an int >= 0, got {tokens!r}")
        with self._lock:
            self.used[agent] = self.used.get(agent, 0) + tokens
            self.used_total += tokens
            self.calls += 1

    def remaining(self, agent: str) -> int:
        with self._lock:
            total_left = max(0, self.total - self.used_total)
            cap = self._role_cap(agent)
            if cap is None:
                return total_left
            agent_left = max(0, cap - self.used.get(agent, 0))
            return min(total_left, agent_left)

    def total_remaining(self) -> int:
        with self._lock:
            return max(0, self.total - self.used_total)

    def summary(self) -> dict:
        with self._lock:
            return {
                "tokens": self.used_total,
                "calls": self.calls,
                "by_agent": {agent: self.used[agent] for agent in sorted(self.used)},
            }
