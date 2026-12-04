"""Module 0: Plan extraction, validation, and deduplication."""
import json
import re

FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S | re.I)


def extract_json(text: str):
    """Return the first JSON object or array in `text`. Raises ValueError when there is none."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("empty reply")
    try:
        return json.loads(text)
    except ValueError:
        pass
    for block in FENCE.findall(text):
        try:
            return json.loads(block)
        except ValueError:
            continue
    decoder = json.JSONDecoder()
    for i, ch in enumerate(text):
        if ch in "{[":
            try:
                value, _ = decoder.raw_decode(text[i:])
                return value
            except ValueError:
                continue
    raise ValueError("no JSON found in the reply")


class PlanError(ValueError):
    """The planner's reply cannot be used. The message is sent back to the planner on its one retry."""


def _norm_question(q: str) -> str:
    return re.sub(r"\s+", " ", q).strip().rstrip("?").strip().casefold()


def parse_plan(raw: str, max_tasks: int = 5, min_tasks: int = 2) -> list[dict]:
    """Turn the planner's reply into a validated list of tasks."""
    try:
        data = extract_json(raw)
    except Exception as exc:
        raise PlanError(f"no JSON plan in the reply: {exc}") from exc

    if isinstance(data, list):
        raw_tasks = data
    elif isinstance(data, dict) and isinstance(data.get("tasks"), list):
        raw_tasks = data["tasks"]
    else:
        raise PlanError(
            "invalid plan shape: expected a JSON list or an object with a 'tasks' list"
        )

    seen: set[str] = set()
    cleaned: list[tuple[str, str]] = []

    for idx, item in enumerate(raw_tasks, start=1):
        if not isinstance(item, dict):
            raise PlanError(f"task {idx} must be a JSON object")

        question = item.get("question")
        if not isinstance(question, str) or not question.strip():
            raise PlanError(f"task {idx} is missing a non-empty 'question'")

        q_clean = question.strip()
        norm = _norm_question(q_clean)
        if not norm:
            raise PlanError(f"task {idx} has an empty 'question'")

        raw_why = item.get("why")
        why_clean = raw_why.strip() if isinstance(raw_why, str) else ""

        if norm in seen:
            continue
        seen.add(norm)
        cleaned.append((q_clean, why_clean))

    capped = cleaned[:max_tasks]
    if len(capped) < min_tasks:
        raise PlanError(
            f"need at least {min_tasks} distinct tasks, got {len(capped)}"
        )

    return [
        {"id": f"T{i}", "question": question, "why": why}
        for i, (question, why) in enumerate(capped, start=1)
    ]
