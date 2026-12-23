from __future__ import annotations

import calendar
import re
from datetime import date, timedelta

WEEKDAYS = {
    "monday": 0, "mon": 0, "tuesday": 1, "tue": 1, "tues": 1,
    "wednesday": 2, "wed": 2, "thursday": 3, "thu": 3, "thur": 3, "thurs": 3,
    "friday": 4, "fri": 4, "saturday": 5, "sat": 5, "sunday": 6, "sun": 6,
}
MONTHS = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3,
    "april": 4, "apr": 4, "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7,
    "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9, "october": 10, "oct": 10,
    "november": 11, "nov": 11, "december": 12, "dec": 12,
}
_MONTH_PAT = "|".join(sorted((k for k in MONTHS if len(k) > 3), key=len, reverse=True))
_MONTH_PAT += "|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec"
_WEEKDAY_PAT = "|".join(sorted(WEEKDAYS, key=len, reverse=True))


def _safe(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def _resolve_year(day: int, month: int, year: int | None, today: date) -> date | None:
    if year is not None:
        if year < 100:
            year += 2000
        return _safe(year, month, day)
    candidate = _safe(today.year, month, day)
    if candidate and candidate < today:
        candidate = _safe(today.year + 1, month, day)
    return candidate


def _relative_finders(text: str, today: date) -> list[tuple[int, date | None, str]]:
    hits: list[tuple[int, date | None, str]] = []

    def add(pattern: str, resolver):
        for m in re.finditer(pattern, text, flags=re.IGNORECASE):
            value, phrase = resolver(m)
            if value is not None or phrase is not None:
                hits.append((m.start(), value, phrase or m.group(0).strip()))

    def fixed(delta_days: int):
        return lambda m: (today + timedelta(days=delta_days), None)

    add(r"\bday\s+after\s+tomorrow\b", fixed(2))
    add(r"\btomorrow\b", fixed(1))
    add(r"\b(?:today|tonight|this\s+evening|this\s+afternoon|this\s+morning)\b", fixed(0))
    add(r"\b(?:eod|end\s+of\s+day|close\s+of\s+business|cob)\b", fixed(0))

    def in_n(m: re.Match):
        n = int(m.group(1))
        unit = m.group(2).lower()
        if n < 0 or n > 365:
            return None, None
        days = n * (7 if unit.startswith("week") else 1)
        return today + timedelta(days=days), None

    add(r"\b(?:in|within)\s+(\d{1,3})\s+(day|days|week|weeks)\b", in_n)

    def weekday(m: re.Match):
        if m.re.groups >= 2:
            prefix = (m.group(1) or "").strip().lower()
            wd = WEEKDAYS[m.group(2).lower()]
        else:
            prefix = ""
            wd = WEEKDAYS[m.group(1).lower()]
        if prefix == "next":
            monday_next = today + timedelta(days=7 - today.weekday())
            return monday_next + timedelta(days=wd), None
        delta = (wd - today.weekday()) % 7
        if prefix == "this" and delta == 0:
            return today, None
        return today + timedelta(days=delta), None

    add(rf"\b(next|this)\s+({_WEEKDAY_PAT})\b", weekday)
    add(rf"\b({_WEEKDAY_PAT})\b", weekday)

    def end_of_week(m: re.Match):
        remaining = 4 - today.weekday()
        return today + timedelta(days=max(0, remaining)), None

    add(r"\b(?:end\s+of\s+(?:the\s+)?week|eow)\b", end_of_week)

    def next_week(m: re.Match):
        return today + timedelta(days=7 - today.weekday()), None

    add(r"\bnext\s+week\b", next_week)

    def end_of_month(m: re.Match):
        last = calendar.monthrange(today.year, today.month)[1]
        return date(today.year, today.month, last), None

    add(r"\b(?:end\s+of\s+(?:the\s+)?month|month[-\s]?end|eom)\b", end_of_month)

    def next_month(m: re.Match):
        y, mo = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
        return date(y, mo, 1), None

    add(r"\bnext\s+month\b", next_month)

    def weekend(m: re.Match):
        sat = today + timedelta(days=(5 - today.weekday()) % 7)
        return sat, None

    add(r"\b(?:this\s+)?weekend\b", weekend)
    return hits


def parse_due(text: str, today: date) -> tuple[str | None, str | None]:
    """Return (ISO due date, original phrase) for the first date-like phrase in text."""
    if not text:
        return None, None
    hits: list[tuple[int, date | None, str]] = []

    for m in re.finditer(r"\b(\d{4})[-/](\d{1,2})[-/](\d{1,2})\b", text):
        d = _safe(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if d:
            hits.append((m.start(), d, m.group(0)))

    for m in re.finditer(r"\b(\d{1,2})[/.](\d{1,2})(?:[/.](\d{2,4}))?\b", text):
        day, month = int(m.group(1)), int(m.group(2))
        if not (1 <= day <= 31 and 1 <= month <= 12):
            continue
        year = int(m.group(3)) if m.group(3) else None
        d = _resolve_year(day, month, year, today)
        if d:
            hits.append((m.start(), d, m.group(0)))

    month_first = re.compile(
        rf"\b(\d{{1,2}})(?:st|nd|rd|th)?(?:\s+of)?\s+({_MONTH_PAT})\b(?:\s*,?\s*(\d{{4}}))?", re.IGNORECASE
    )
    for m in month_first.finditer(text):
        day = int(m.group(1))
        month = MONTHS[m.group(2).lower()]
        year = int(m.group(3)) if m.group(3) else None
        d = _resolve_year(day, month, year, today)
        if d:
            hits.append((m.start(), d, m.group(0)))

    day_first = re.compile(
        rf"\b({_MONTH_PAT})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:\s*,?\s*(\d{{4}}))?\b", re.IGNORECASE
    )
    for m in day_first.finditer(text):
        month = MONTHS[m.group(1).lower()]
        day = int(m.group(2))
        year = int(m.group(3)) if m.group(3) else None
        d = _resolve_year(day, month, year, today)
        if d:
            hits.append((m.start(), d, m.group(0)))

    hits.extend(_relative_finders(text, today))
    if not hits:
        return None, None
    hits.sort(key=lambda item: item[0])
    _, due, phrase = hits[0]
    return (due.isoformat() if due else None), phrase.strip()


def contains_vague_due(text: str) -> str | None:
    m = re.search(r"\b(asap|as\s+soon\s+as\s+possible|soon|sometime|shortly|next\s+available)\b", text or "", re.IGNORECASE)
    return m.group(0) if m else None
