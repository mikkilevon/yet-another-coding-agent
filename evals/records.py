"""Pure helpers for result records: batch ids, prompt hashes and the summary grouping."""

import hashlib
import json
import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from harness.usage import Usage, total_usage

NO_BATCH_ID = "(none)"


def new_batch_id(now: datetime | None = None) -> str:
    """Sortable by start time, unique per invocation."""
    moment = now if now is not None else datetime.now(UTC)
    return f"{moment:%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:4]}"


def prompt_hash(system: str, tools: list[dict[str, Any]]) -> str:
    """Changes whenever the system prompt or a tool definition changes."""
    text = json.dumps({"system": system, "tools": tools}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def group_records(records: list[dict[str, Any]]) -> dict[tuple[str, str], list[dict[str, Any]]]:
    """Group by (batch_id, model), in order of first appearance.

    Records from before the rename have run_id instead; records older still have neither.
    """
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for record in records:
        batch = record.get("batch_id") or record.get("run_id") or NO_BATCH_ID
        key = (batch, record["model"])
        groups.setdefault(key, []).append(record)
    return groups


def usage_fields(steps: list[dict[str, Any]] | None) -> dict[str, Any]:
    """The total usage and the usage per step. Both are None when the workflow failed."""
    total = None if steps is None else asdict(total_usage([Usage(**step) for step in steps]))
    return {"usage": total, "usage_steps": steps}


def pass_counts(records: list[dict[str, Any]]) -> dict[str, tuple[int, int]]:
    """Map each case to (passed, total)."""
    counts: dict[str, list[int]] = {}
    for record in records:
        passed_and_total = counts.setdefault(record["case"], [0, 0])
        passed_and_total[0] += bool(record["passed"])
        passed_and_total[1] += 1
    return {case: (passed, total) for case, (passed, total) in counts.items()}
