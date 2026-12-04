"""Module 1: Worker contract validation and resilient handoff."""


class TransientError(Exception):
    """A failure worth one retry: a rate limit, a timeout, a dropped connection."""


def validate_result(result, envelope: dict) -> str | None:
    """Return None when `result` honours the return contract, else one line saying what is wrong."""
    if not isinstance(result, dict):
        return "result must be a dict"

    expected_id = envelope.get("task_id")
    if "task_id" not in result or result["task_id"] != expected_id:
        return f"wrong task_id: expected {expected_id!r}, got {result.get('task_id')!r}"

    status = result.get("status")
    if status not in ("done", "partial"):
        return f"invalid status {status!r}: expected 'done' or 'partial'"

    notes = result.get("notes")
    if not isinstance(notes, list):
        return "notes must be a list"

    for i, note in enumerate(notes, start=1):
        if not isinstance(note, dict):
            return f"note {i} must be a dict"
        for field in ("claim", "quote", "url"):
            val = note.get(field)
            if not isinstance(val, str) or not val.strip():
                return f"note {i} missing non-empty {field!r}"
        if not note["url"].startswith(("http://", "https://")):
            return f"note {i} url must start with http:// or https://"

    if status == "done" and not notes:
        return "status 'done' requires at least one note"

    return None


def handoff(envelope: dict, worker, retries: int = 1) -> dict:
    """Run one task through `worker(envelope)` with at most `retries` retries. Never raises."""
    task_id = envelope.get("task_id")
    attempts = 0
    current_envelope = envelope
    max_attempts = max(1, retries + 1)

    for attempt in range(max_attempts):
        attempts += 1
        try:
            result = worker(current_envelope)
        except TransientError as exc:
            if attempt + 1 >= max_attempts:
                return {
                    "task_id": task_id,
                    "status": "failed",
                    "notes": [],
                    "attempts": attempts,
                    "error": f"TransientError: {exc}",
                }
            continue
        except Exception as exc:
            return {
                "task_id": task_id,
                "status": "failed",
                "notes": [],
                "attempts": attempts,
                "error": f"{type(exc).__name__}: {exc}",
            }

        problem = validate_result(result, envelope)
        if problem is None:
            return {
                "task_id": task_id,
                "status": result["status"],
                "notes": result["notes"],
                "attempts": attempts,
                "error": None,
            }

        if attempt + 1 >= max_attempts:
            return {
                "task_id": task_id,
                "status": "invalid",
                "notes": [],
                "attempts": attempts,
                "error": problem,
            }

        current_envelope = {**envelope, "feedback": problem}

    return {
        "task_id": task_id,
        "status": "failed",
        "notes": [],
        "attempts": attempts,
        "error": "no attempts executed",
    }
