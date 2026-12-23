from __future__ import annotations

import re
from datetime import date, timedelta

from .dates import contains_vague_due, parse_due
from .models import ActionItem, Extraction, clean_owner, clean_priority, normalise_key

BULLET_RE = re.compile(r"^\s*(?:[-*•‣◦]|\d{1,2}[.)])\s+")
TIME_RE = re.compile(r"^\s*(?:\[?\d{1,2}:\d{2}(?::\d{2})?\s*(?:am|pm)?\]?\s*[-\u2013]?\s*)+", re.IGNORECASE)
SPEAKER_RE = re.compile(r"^([A-Za-z][A-Za-z'’-]+(?:\s+[A-Z][A-Za-z'’-]+)?)\s*:\s*(.+)$")
ACTION_PREFIX_RE = re.compile(r"^(?:action(?:\s+item)?s?|to[\s-]?do|task|follow[\s-]?up)\s*[:\-]\s*", re.IGNORECASE)
DECISION_PREFIX_RE = re.compile(r"^(?:decisions?|agreed|we agreed|we decided|decided|resolved)\s*[:\-]\s*", re.IGNORECASE)
QUESTION_PREFIX_RE = re.compile(r"^(?:open\s+question|question|q)\s*[:\-]\s*", re.IGNORECASE)
CONTEXT_LABELS = {
    "note", "notes", "summary", "agenda", "attendees", "present", "date", "time",
    "minutes", "meeting", "subject", "re", "from", "to", "cc", "bcc", "location",
    "project", "sprint", "standup", "stand-up", "call", "sync", "chat", "transcript",
}
NON_NAMES = {
    "i", "we", "you", "they", "he", "she", "it", "this", "that", "these", "those",
    "the", "a", "an", "everyone", "everybody", "someone", "somebody", "nobody",
    "please", "kindly", "can", "could", "would", "will", "should", "must", "let",
    "action", "todo", "also", "then", "next", "finally", "first", "second", "last",
    "hr", "qa", "ui", "ux", "api", "it", "ops", "dev", "pr", "eod", "asap",
    "remember", "reminder", "note", "notes", "decision", "summary", "done", "okay", "ok",
    "nice", "optional", "everyone", "all",
}
ACTION_VERBS = {
    "send", "email", "call", "book", "schedule", "prepare", "review", "update", "fix",
    "build", "write", "draft", "share", "submit", "confirm", "test", "follow", "check",
    "pay", "renew", "upload", "create", "clean", "refactor", "deploy", "contact",
    "remind", "collect", "organise", "organize", "finalise", "finalize", "plan", "set",
    "make", "get", "ask", "add", "remove", "merge", "publish", "record", "register",
    "apply", "order", "print", "backup", "buy", "bring", "reply", "respond", "escalate",
    "investigate", "verify", "document", "circle", "sync", "meet", "ping", "chat",
    "start", "finish", "complete", "deliver", "install", "setup", "configure", "migrate",
    "back", "fill", "sign", "approve", "prioritise", "prioritize", "assign", "pick",
}
HIGH_WORDS = re.compile(
    r"\b(urgent|urgently|asap|as\s+soon\s+as\s+possible|immediately|critical|blocker|"
    r"high\s+priority|top\s+priority|today|tonight|eod|end\s+of\s+day|before\s+noon)\b",
    re.IGNORECASE,
)
LOW_WORDS = re.compile(
    r"\b(low\s+priority|whenever|someday|nice\s+to\s+have|if\s+there(?:'s| is)\s+time|"
    r"if\s+time\s+permits|optional|no\s+rush|not\s+urgent)\b",
    re.IGNORECASE,
)
NON_ACTION_PREDICATE = re.compile(
    r"^(?:be\s+(?:held|done|cancelled|canceled|final|ready|over|on|off|there|here|late|early|good|bad|great|fine|available|unavailable)|"
    r"take\s+place|happen|begin|end|start|finish|last|continue|remain|seem|look|sound|mean|include|consist|depend)\b",
    re.IGNORECASE,
)
CONTEXT_LINE_START = (
    "we discussed", "we talked", "we went over", "the meeting", "this is", "just a",
    "for context", "background:", "fyi", "thanks everyone", "thank you all",
)


def _split_sentences(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    # Split coordinated commitments into separate items: "I'll pull X, and I'll draft Y".
    text = re.sub(r",?\s+and\s+(?=(?:I|we)(?:'ll|’ll|\s+will)\b)", ". ", text, flags=re.IGNORECASE)
    text = re.sub(r",?\s+and\s+(?=[A-Z][a-z]+\s+(?:will|is\s+going\s+to|to)\b)", ". ", text)
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"“(])|(?<=;)\s+", text)
    return [p.strip() for p in parts if p.strip()]


def _strip_due_phrase(task: str, due_text: str | None) -> str:
    if not due_text:
        return task
    trimmed = re.sub(
        r"[,\s]*(?:by|due|on|before|until|for)?\s*" + re.escape(due_text) + r"\s*$", "", task, flags=re.IGNORECASE
    ).strip(" ,-;")
    trimmed = re.sub(r"\s+(?:by|due|on|before|until|for)$", "", trimmed, flags=re.IGNORECASE).strip(" ,-;")
    return trimmed if len(trimmed) >= 3 else task


def _clean_task(task: str) -> str:
    task = re.sub(r"\s+", " ", task).strip(" \t-\u2013\u2014:;,.\"'?!")
    task = re.sub(r"^(?:please|kindly)\s+", "", task, flags=re.IGNORECASE).strip()
    task = re.sub(r"^(?:to|that)\s+", "", task, flags=re.IGNORECASE).strip()
    task = re.sub(r"^(?:also|then|just)\s+", "", task, flags=re.IGNORECASE).strip()
    if not task:
        return ""
    task = task[0].upper() + task[1:]
    if len(task) > 240:
        task = task[:237].rstrip() + "..."
    return task


def _title_owner(token: str) -> str:
    token = token.strip()
    if token.lower() in {"i", "me", "myself"}:
        return "Me"
    return " ".join(part.capitalize() if part.islower() else part for part in token.split())


def _speaker_owner(speaker: str | None) -> str:
    if not speaker:
        return "Unassigned"
    speaker = speaker.strip()
    if not speaker or speaker.lower() in {"me", "i", "myself"}:
        return "Me"
    return _title_owner(speaker)


def _looks_like_name(token: str) -> bool:
    if not token or token.lower() in NON_NAMES:
        return False
    if token.lower() in ACTION_VERBS:
        return False
    return bool(re.match(r"^[A-Z]", token))


def _detect_action(sentence: str, speaker: str | None, forced: bool) -> tuple[str, str] | None:
    s = sentence.strip()
    s = re.sub(r"^(?:also|and|then|plus|so|ok(?:ay)?|btw|by\s+the\s+way)[,\s]+", "", s, flags=re.IGNORECASE)
    if not s:
        return None
    speaker_name = _speaker_owner(speaker) if speaker else "Me"

    m = re.match(
        r"^(?P<name>[A-Z][A-Za-z'’-]+(?:\s+[A-Z][A-Za-z'’-]+)?)\s+"
        r"(?:will|shall|is\s+going\s+to|is\s+to|must|should|needs?\s+to|has\s+to|agreed\s+to|volunteered\s+to|to)\s+"
        r"(?P<rest>.+)$",
        s,
    )
    if m and _looks_like_name(m.group("name")):
        rest = m.group("rest").strip()
        if not NON_ACTION_PREDICATE.match(rest):
            return clean_owner(m.group("name")), _clean_task(rest)

    m = re.match(
        r"^I(?:'ll|’ll|\s+will|\s+shall|\s+am\s+going\s+to|\s+need\s+to|\s+must|\s+should|\s+have\s+to|\s+have\s+got\s+to)\s+(?P<rest>.+)$",
        s,
    )
    if m:
        rest = m.group("rest").strip()
        if not NON_ACTION_PREDICATE.match(rest):
            return clean_owner(speaker if speaker else "Me"), _clean_task(rest)

    m = re.match(
        r"^We(?:'ll|’ll|\s+will|\s+shall|\s+need\s+to|\s+must|\s+should|\s+have\s+to|\s+need\s+to)\s+(?P<rest>.+)$",
        s,
    )
    if m:
        rest = m.group("rest").strip()
        if not NON_ACTION_PREDICATE.match(rest):
            owner = _speaker_owner(speaker) if speaker and not speaker.lower().startswith("speaker") else "Unassigned"
            return owner, _clean_task(rest)

    m = re.match(r"^(?:please|kindly)[,\s]+(?P<rest>.+)$", s, re.IGNORECASE)
    if m:
        rest = m.group("rest").strip()
        nm = re.match(r"^(?P<name>[A-Z][A-Za-z'’-]+)[,\s]+(?P<task>.+)$", rest)
        if nm and _looks_like_name(nm.group("name")) and len(nm.group("name")) <= 20:
            return clean_owner(nm.group("name")), _clean_task(nm.group("task"))
        return "Unassigned", _clean_task(rest)

    m = re.match(r"^(?:@|at\s+)?(?P<name>[A-Za-z][A-Za-z'’-]+)[,\s]+please[,\s]+(?P<rest>.+)$", s, re.IGNORECASE)
    if m and _looks_like_name(_title_owner(m.group("name"))):
        return clean_owner(m.group("name")), _clean_task(m.group("rest"))

    m = re.match(r"^(?i:can|could|would|will)\s+(?P<who>[Yy]ou|[A-Z][A-Za-z'’-]+)\s+(?P<rest>.+)$", s)
    if m and (m.group("who").lower() == "you" or _looks_like_name(m.group("who"))):
        rest = m.group("rest").strip()
        if not NON_ACTION_PREDICATE.match(rest):
            owner = "Unassigned" if m.group("who").lower() == "you" else clean_owner(m.group("who"))
            return owner, _clean_task(rest)

    m = re.match(r"^(?:remember|reminder)\s*(?:to|:)\s*(?P<rest>.+)$", s, re.IGNORECASE)
    if not m:
        m = re.match(r"^(?:don'?t\s+forget|do\s+not\s+forget)\s+to\s+(?P<rest>.+)$", s, re.IGNORECASE)
    if m:
        return clean_owner(speaker if speaker else "Me"), _clean_task(m.group("rest"))

    m = re.match(r"^(?P<name>[A-Z][A-Za-z'’-]+),\s*(?:please\s+)?(?P<rest>.+)$", s)
    if m and _looks_like_name(m.group("name")):
        verb = m.group("rest").split(" ", 1)[0].lower().strip(".,!?:;")
        if verb in ACTION_VERBS:
            return clean_owner(m.group("name")), _clean_task(m.group("rest"))

    if forced:
        nm = re.match(r"^(?P<name>[A-Z][A-Za-z'’-]+)\s*[-\u2013:]\s*(?P<rest>.+)$", s)
        if nm and _looks_like_name(nm.group("name")):
            return clean_owner(nm.group("name")), _clean_task(nm.group("rest"))
        return clean_owner(speaker) if speaker else "Unassigned", _clean_task(s)

    first_word = s.split(" ", 1)[0].lower().strip(".,!?:;")
    if first_word in ACTION_VERBS and not s.endswith("?"):
        return clean_owner(speaker) if speaker else "Unassigned", _clean_task(s)

    return None


def _priority_for(sentence: str, due_date: str | None, today: date) -> str:
    if LOW_WORDS.search(sentence) and not HIGH_WORDS.search(sentence):
        return "low"
    if HIGH_WORDS.search(sentence):
        return "high"
    if due_date:
        try:
            due = date.fromisoformat(due_date)
            if due <= today + timedelta(days=1):
                return "high"
        except ValueError:
            pass
    return "medium"


def _summary(context: list[str], items: list[ActionItem]) -> str:
    high = sum(1 for item in items if item.priority == "high")
    if context:
        base = " ".join(context[:2]).strip()
        if len(base) > 300:
            base = base[:297].rstrip() + "..."
        tail = f" ({len(items)} action item{'s' if len(items) != 1 else ''} found, {high} high priority.)"
        return (base + tail).strip()
    return f"{len(items)} action item{'s' if len(items) != 1 else ''} found, {high} high priority. No other summary context in the note."


def extract(text: str, today: date) -> Extraction:
    """Deterministic fallback extractor. High precision, never invents owners or dates."""
    items: list[ActionItem] = []
    seen: set[str] = set()
    decisions: list[str] = []
    questions: list[str] = []
    context: list[str] = []

    lines = [ln.strip() for ln in (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    for raw_line in lines:
        if not raw_line or re.fullmatch(r"[-_=*~ ]{3,}", raw_line):
            continue
        line = TIME_RE.sub("", raw_line).strip()
        had_bullet = bool(BULLET_RE.match(line))
        if had_bullet:
            line = BULLET_RE.sub("", line).strip()
        if not line:
            continue

        speaker: str | None = None
        forced = False
        low_hint = False
        label_check = re.match(r"^([A-Za-z][A-Za-z0-9' -]{1,24}?)\s*:\s*(.*)$", line)
        if label_check:
            label = label_check.group(1).strip()
            rest = label_check.group(2).strip()
            low_label = label.lower()
            if low_label in CONTEXT_LABELS:
                continue
            if low_label in {"nice to have", "optional", "low priority", "whenever"}:
                forced = True
                low_hint = True
                line = rest
            elif ACTION_PREFIX_RE.match(line):
                forced = True
                line = ACTION_PREFIX_RE.sub("", line).strip()
            elif DECISION_PREFIX_RE.match(line):
                if rest:
                    decisions.append(rest[:240])
                continue
            elif QUESTION_PREFIX_RE.match(line):
                if rest:
                    questions.append(rest[:240])
                continue
            elif len(label.split()) <= 2 and label[0].isupper():
                speaker = label
                line = rest
        elif ACTION_PREFIX_RE.match(line):
            forced = True
            line = ACTION_PREFIX_RE.sub("", line).strip()
        elif DECISION_PREFIX_RE.match(line):
            rest = DECISION_PREFIX_RE.sub("", line).strip()
            if rest:
                decisions.append(rest[:240])
            continue
        elif QUESTION_PREFIX_RE.match(line):
            rest = QUESTION_PREFIX_RE.sub("", line).strip()
            if rest:
                questions.append(rest[:240])
            continue

        for sentence in _split_sentences(line):
            s = sentence.strip()
            if len(s) < 3:
                continue
            lower = s.lower()

            if s.endswith("?") and not re.match(r"^(?:can|could|would|will)\s+you\b|^please\b|^kindly\b", lower):
                questions.append(s[:240])
                continue

            if re.search(r"\b(we\s+decided|we\s+agreed|we\s+settled\s+on|we're\s+going\s+with|we\s+are\s+going\s+with|final\s+decision|agreed\s+to\s+go)\b", lower) and not forced:
                decisions.append(s[:240])
                continue

            action = _detect_action(s, speaker, forced)
            if action:
                owner, task = action
                if not task or len(task) < 3 or not re.search(r"[A-Za-z]", task):
                    continue
                due_date, due_text = parse_due(s, today)
                if not due_date:
                    vague = contains_vague_due(s)
                    if vague:
                        due_text = vague
                task = _strip_due_phrase(task, due_text) or task
                priority = "low" if low_hint else _priority_for(s, due_date, today)
                key = normalise_key(task, owner, due_date)
                if key in seen:
                    continue
                seen.add(key)
                items.append(ActionItem(
                    task=task,
                    owner=clean_owner(owner),
                    due_date=due_date,
                    due_text=due_text,
                    priority=clean_priority(priority),
                    evidence=s[:300],
                ))
                if len(items) >= 30:
                    break
                continue

            if any(lower.startswith(prefix) for prefix in CONTEXT_LINE_START):
                context.append(s)
            elif len(s) >= 30 and not forced and not re.match(r"^(?:hi|hello|hey|thanks|cheers|regards)\b", lower):
                context.append(s)
        if len(items) >= 30:
            break

    decisions = list(dict.fromkeys(decisions))[:8]
    questions = list(dict.fromkeys(questions))[:8]
    context = list(dict.fromkeys(context))[:3]
    return Extraction(
        summary=_summary(context, items),
        action_items=items,
        decisions=decisions,
        open_questions=questions,
        engine="offline-heuristic",
    )
