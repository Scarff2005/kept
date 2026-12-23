from __future__ import annotations

from dataclasses import dataclass, field

PRIORITIES = ("high", "medium", "low")


@dataclass
class ActionItem:
    task: str
    owner: str | None = None
    due_date: str | None = None
    due_text: str | None = None
    priority: str = "medium"
    evidence: str | None = None
    project: str | None = None


@dataclass
class Extraction:
    summary: str
    action_items: list[ActionItem] = field(default_factory=list)
    decisions: list[str] = field(default_factory=list)
    open_questions: list[str] = field(default_factory=list)
    engine: str = "offline-heuristic"


import re as _re


def normalise_key(task: str, owner: str | None, due_date: str | None) -> str:
    def squash(value: str | None) -> str:
        return _re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()
    return f"{squash(task)}|{squash(owner)}|{due_date or ''}"


def clean_priority(value: str | None) -> str:
    if value and value.strip().lower() in PRIORITIES:
        return value.strip().lower()
    return "medium"


def clean_owner(value: str | None) -> str:
    if not value:
        return "Unassigned"
    owner = " ".join(str(value).strip().split())
    if not owner or len(owner) > 60:
        return "Unassigned"
    lowered = owner.lower()
    if lowered in {"i", "me", "myself"}:
        return "Me"
    if lowered in {"you", "yourself", "unassigned", "someone", "anyone", "tbd", "n/a", "none"}:
        return "Unassigned"
    return " ".join(part.capitalize() if part.islower() else part for part in owner.split())
