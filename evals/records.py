"""Pure helpers for result records: run ids, prompt hashes and the summary grouping."""
import hashlib
import json
import uuid
from datetime import datetime, timezone

NO_RUN_ID = "(none)"


def new_run_id(now: datetime | None = None) -> str:
    """Sortable by start time, unique per invocation."""
    moment = now if now is not None else datetime.now(timezone.utc)
    return f"{moment:%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:4]}"


def prompt_hash(system: str, tools: list[dict]) -> str:
    """Changes whenever the system prompt or a tool definition changes."""
    text = json.dumps({"system": system, "tools": tools}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def group_records(records: list[dict]) -> dict[tuple[str, str], list[dict]]:
    """Group by (run_id, model), in order of first appearance. Old records have no run_id."""
    groups: dict[tuple[str, str], list[dict]] = {}
    for record in records:
        key = (record.get("run_id", NO_RUN_ID), record["model"])
        groups.setdefault(key, []).append(record)
    return groups


def pass_counts(records: list[dict]) -> dict[str, tuple[int, int]]:
    """Map each case to (passed, total)."""
    counts: dict[str, list[int]] = {}
    for record in records:
        passed_and_total = counts.setdefault(record["case"], [0, 0])
        passed_and_total[0] += bool(record["passed"])
        passed_and_total[1] += 1
    return {case: (passed, total) for case, (passed, total) in counts.items()}
