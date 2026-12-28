"""What a run used: tokens, time and cost. None means unknown, never zero."""

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Usage:
    """The usage of one step, or the total of several.

    tool_seconds is read from the workflow clock, so it includes Temporal's retries and any time
    the worker was down while a tool ran. Approval waits are left out.
    """

    tokens_in: int | None
    tokens_out: int | None
    model_seconds: float
    tool_seconds: float
    cost: float | None


@dataclass(frozen=True)
class ModelReply:
    """The model's message and the usage of the call. Its tools have not run yet."""

    message: dict[str, Any]
    usage: Usage


def parse_cost(header: str | None) -> float | None:
    """The cost in a LiteLLM response header, or None when it is missing or not a valid cost."""
    try:
        cost = float(header or "")
    except ValueError:
        return None
    return cost if math.isfinite(cost) and cost >= 0 else None


def _sum_known[N: (int, float)](values: Iterable[N | None], zero: N) -> N | None:
    """The sum, or None when any value is unknown."""
    total = zero
    for value in values:
        if value is None:
            return None
        total += value
    return total


def total_usage(steps: Sequence[Usage]) -> Usage:
    return Usage(
        tokens_in=_sum_known((step.tokens_in for step in steps), 0),
        tokens_out=_sum_known((step.tokens_out for step in steps), 0),
        model_seconds=sum((step.model_seconds for step in steps), 0.0),
        tool_seconds=sum((step.tool_seconds for step in steps), 0.0),
        cost=_sum_known((step.cost for step in steps), 0.0),
    )


def _count_text(count: int | None) -> str:
    return "unknown" if count is None else f"{count:,}"


def usage_line(steps: Sequence[Usage]) -> str:
    """The one-line summary the CLI prints when a run ends."""
    total = total_usage(steps)
    cost = "unknown" if total.cost is None else f"${total.cost:.6f}"
    return (
        f"{len(steps)} step{'' if len(steps) == 1 else 's'}, "
        f"{_count_text(total.tokens_in)} tokens in, {_count_text(total.tokens_out)} tokens out, "
        f"model {total.model_seconds:.1f}s, tools {total.tool_seconds:.1f}s, cost {cost}"
    )
