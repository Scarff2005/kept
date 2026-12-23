from __future__ import annotations

from datetime import date, datetime, timedelta

from . import ai, heuristics, retrieval
from .config import Settings
from .models import ActionItem, Extraction
from .storage import Repository

PRIORITY_SCORE = {"high": 30, "medium": 12, "low": 0}
PRIORITY_RANK = {"high": 0, "medium": 1, "low": 2}


def _iso(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def _sort_key(item: dict, today: date) -> tuple:
    due = _iso(item.get("due_date"))
    done = bool(item.get("done"))
    score = PRIORITY_SCORE.get(item.get("priority", "medium"), 12)
    if due:
        days = (due - today).days
        if days < 0:
            score += 120 - max(days, -365)
        elif days == 0:
            score += 100
        elif days == 1:
            score += 85
        elif days <= 7:
            score += 70 - days * 4
        else:
            score += 25
    if done:
        score = -1000
    return (-score, PRIORITY_RANK.get(item.get("priority", "medium"), 1), due or date.max)


def _due_meta(item: dict, today: date) -> tuple[str, str]:
    if item.get("done"):
        return "Done", "done"
    due = _iso(item.get("due_date"))
    if due is None:
        label = item.get("due_text") or "No date"
        return label, "unscheduled"
    days = (due - today).days
    if days < 0:
        return f"Overdue by {-days}d", "overdue"
    if days == 0:
        return "Due today", "today"
    if days == 1:
        return "Due tomorrow", "soon"
    if days <= 7:
        return f"Due {due.strftime('%a %d %b')}", "soon"
    return f"Due {due.strftime('%d %b %Y')}", "later"


def _decorate(item: dict, today: date) -> dict:
    item = dict(item)
    label, state = _due_meta(item, today)
    item["due_label"] = label
    item["due_state"] = state
    return item


class OrganiserService:
    def __init__(self, repo: Repository, settings: Settings, extractor=None):
        self.repo = repo
        self.settings = settings
        self.extractor = extractor  # tests can inject a deterministic extractor

    # ---- notes -----------------------------------------------------------
    def add_note(self, text: str, title: str | None = None, project: str | None = None) -> dict:
        text = (text or "").strip()
        if not text:
            raise ValueError("Note text is empty")
        today = date.today()
        project = (project or "").strip()[:60] or None
        title = (title or "").strip()[:80] or self._default_title(text, today)

        fallback_reason = None
        try:
            if self.extractor is not None:
                extraction: Extraction = self.extractor(text, today)
            elif ai.resolve_provider(self.settings) is None:
                extraction = heuristics.extract(text, today)
            else:
                extraction = ai.extract(text, today, self.settings)
        except ai.AIError as exc:
            extraction = heuristics.extract(text, today)
            extraction.engine = "offline-fallback"
            fallback_reason = str(exc)[:240]

        note, added, duplicates = self.repo.save_note(
            title=title, project=project, raw_text=text, summary=extraction.summary,
            decisions=extraction.decisions, questions=extraction.open_questions,
            engine=extraction.engine, items=extraction.action_items,
        )
        return {
            "note": note,
            "summary": note["summary"],
            "action_items": [_decorate(item, today) for item in added],
            "duplicates": duplicates,
            "decisions": note["decisions"],
            "open_questions": note["open_questions"],
            "engine": extraction.engine,
            "fallback_reason": fallback_reason,
        }

    @staticmethod
    def _default_title(text: str, today: date) -> str:
        first_line = next((ln.strip(" #*-") for ln in text.splitlines() if ln.strip()), "")
        if 3 <= len(first_line) <= 60:
            return first_line
        return f"Note {today.strftime('%d %b')} {datetime.now().strftime('%H:%M')}"

    # ---- items -----------------------------------------------------------
    def list_items(self, status: str = "open", project: str | None = None, owner: str | None = None) -> dict:
        today = date.today()
        rows = self.repo.list_items(status)
        rows = [_decorate(r, today) for r in rows if not r.get("error")]
        if project:
            rows = [r for r in rows if (r.get("project") or "") == project]
        if owner:
            rows = [r for r in rows if r["owner"].lower() == owner.lower()]
        rows.sort(key=lambda item: _sort_key(item, today))
        items = self.repo.list_items("all")
        projects = sorted({(i.get("project") or "").strip() for i in items if (i.get("project") or "").strip()})
        owners = sorted({i["owner"] for i in items if i.get("owner")})
        return {"items": rows, "projects": projects, "owners": owners, "today": today.isoformat()}

    def update_item(self, item_id: int, changes: dict) -> dict | None:
        clean: dict = {}
        if "done" in changes and changes["done"] is not None:
            clean["done"] = bool(changes["done"])
        if "due_date" in changes:
            value = changes["due_date"]
            if value in (None, ""):
                clean["due_date"] = None
            else:
                parsed = _iso(str(value))
                if parsed is None:
                    raise ValueError("due_date must be YYYY-MM-DD or null")
                clean["due_date"] = parsed.isoformat()
        if "priority" in changes and changes["priority"] is not None:
            value = str(changes["priority"]).lower()
            if value not in PRIORITY_SCORE:
                raise ValueError("priority must be high, medium or low")
            clean["priority"] = value
        if "owner" in changes and changes["owner"] is not None:
            owner = str(changes["owner"]).strip()[:60]
            clean["owner"] = owner or "Unassigned"
        updated = self.repo.update_item(item_id, clean)
        return _decorate(updated, date.today()) if updated else None

    def delete_item(self, item_id: int) -> bool:
        return self.repo.delete_item(item_id)

    def plan(self) -> dict:
        today = date.today()
        items = [_decorate(r, today) for r in self.repo.list_items("open")]
        items.sort(key=lambda item: _sort_key(item, today))
        buckets = {"overdue": [], "today": [], "week": [], "high": [], "later": [], "unscheduled": []}
        for item in items:
            due = _iso(item.get("due_date"))
            if due is None:
                buckets["high" if item["priority"] == "high" else "unscheduled"].append(item)
            elif due < today:
                buckets["overdue"].append(item)
            elif due == today:
                buckets["today"].append(item)
            elif due <= today + timedelta(days=7):
                buckets["week"].append(item)
            elif item["priority"] == "high":
                buckets["high"].append(item)
            else:
                buckets["later"].append(item)
        labels = [
            ("overdue", "Overdue"), ("today", "Today"), ("week", "Next 7 days"),
            ("high", "High priority, no near date"), ("later", "Later"), ("unscheduled", "Unscheduled"),
        ]
        groups = [{"key": key, "label": label, "items": buckets[key]} for key, label in labels if buckets[key]]
        return {"today": today.isoformat(), "groups": groups, "open_count": len(items)}

    # ---- ask -------------------------------------------------------------
    def ask(self, question: str) -> dict:
        question = (question or "").strip()
        if not question:
            raise ValueError("Question is empty")
        notes = self.repo.list_notes()
        items = self.repo.list_items("all")
        excerpts = retrieval.score_notes(question, notes, items, limit=3)
        if not excerpts:
            return {"answer": "I could not find anything about that in your notes yet.", "sources": [], "engine": "none"}
        sources = [ex["title"] for ex in excerpts]
        provider = ai.resolve_provider(self.settings)
        if provider is not None:
            try:
                text, engine = ai.answer(question, excerpts, self.settings)
                return {"answer": text, "sources": sources, "engine": engine}
            except ai.AIError:
                pass
        return {"answer": self._offline_answer(question, excerpts), "sources": sources, "engine": "offline-retrieval"}

    @staticmethod
    def _offline_answer(question: str, excerpts: list[dict]) -> str:
        query = retrieval.tokens(question)
        lines = ["Here is what your notes say:"]
        for ex in excerpts:
            sentences = [s.strip() for s in ex["text"].replace("\n", " ").split(". ") if s.strip()]
            picked = []
            for sentence in sentences:
                low = sentence.lower()
                if any(token in low for token in query):
                    picked.append(sentence[:220].rstrip(" .") + ".")
                if len(picked) >= 2:
                    break
            if not picked:
                picked = [sentences[0][:220].rstrip(" .") + "."] if sentences else [ex["text"][:200]]
            lines.append(f"- [{ex['title']}] " + " ".join(picked))
        return "\n".join(lines)

    # ---- misc ------------------------------------------------------------
    def stats(self) -> dict:
        today = date.today()
        counts = self.repo.counts()
        items = self.repo.list_items("open")
        overdue = sum(1 for i in items if (d := _iso(i.get("due_date"))) and d < today)
        due_today = sum(1 for i in items if _iso(i.get("due_date")) == today)
        return {**counts, "overdue": overdue, "due_today": due_today, "today": today.isoformat()}

    def health(self) -> dict:
        described = ai.describe(self.settings)
        return {**described, "offline_fallback": True, "status": "ok"}
