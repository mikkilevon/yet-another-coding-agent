"""Approval of commands: the automatic decision and the reading of the user's answer. Pure logic."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Answer:
    """decision is "y" (run once), "n" (reject) or "a" (run, and approve this exact command for the run)."""

    decision: str
    reason: str = ""


def auto_decision(command: str, allowed: tuple[str, ...]) -> tuple[bool, str]:
    """Approve only an exact match of an allowed command. Otherwise reject and list the allowed ones."""
    if command in allowed:
        return True, ""
    listing = ", ".join(allowed) if allowed else "(none)"
    return False, f"REJECTED: not an allowed command. Allowed: {listing}"


def parse_answer(text: str) -> Answer | None:
    """Read the user's answer at the prompt. None for anything other than y, a or n [reason]."""
    word, _, reason = text.strip().partition(" ")
    decision = word.lower()
    if decision in ("y", "a") and not reason.strip():
        return Answer(decision)
    if decision == "n":
        return Answer("n", reason.strip())
    return None


def rejected_text(reason: str) -> str:
    """The text the model reads for a command the user rejected."""
    return f"REJECTED by user: {reason}" if reason else "REJECTED by user"
