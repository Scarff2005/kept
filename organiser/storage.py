from __future__ import annotations

import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .models import ActionItem

SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    project TEXT,
    raw_text TEXT NOT NULL,
    summary TEXT NOT NULL,
    decisions_json TEXT NOT NULL DEFAULT '[]',
    questions_json TEXT NOT NULL DEFAULT '[]',
    engine TEXT NOT NULL DEFAULT 'offline-heuristic',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
    task TEXT NOT NULL,
    norm_task TEXT NOT NULL,
    owner TEXT NOT NULL DEFAULT 'Unassigned',
    due_date TEXT,
    due_text TEXT,
    priority TEXT NOT NULL DEFAULT 'medium',
    done INTEGER NOT NULL DEFAULT 0,
    evidence TEXT,
    project TEXT,
    created_at TEXT NOT NULL,
    completed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_items_due ON items(due_date);
CREATE INDEX IF NOT EXISTS idx_items_done ON items(done);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _squash(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _row_to_item(row: sqlite3.Row) -> dict:
    data = dict(row)
    data["done"] = bool(data["done"])
    return data


def _row_to_note(row: sqlite3.Row) -> dict:
    data = dict(row)
    data["decisions"] = json.loads(data.pop("decisions_json") or "[]")
    data["open_questions"] = json.loads(data.pop("questions_json") or "[]")
    return data


class Repository:
    def __init__(self, db_path: str):
        self.db_path = db_path
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def save_note(
        self, title: str, project: str | None, raw_text: str,
        summary: str, decisions: list[str], questions: list[str], engine: str,
        items: list[ActionItem],
    ) -> tuple[dict, list[dict], list[dict]]:
        """Insert the note and its new action items in one transaction.

        An item with the same normalised task, owner and due date already in the
        tracker is not inserted again; it is returned in `duplicates` with a link.
        """
        created = _now()
        added: list[dict] = []
        duplicates: list[dict] = []
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO notes (title, project, raw_text, summary, decisions_json, questions_json, engine, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (title, project, raw_text, summary, json.dumps(decisions), json.dumps(questions), engine, created),
            )
            note_id = cur.lastrowid
            for item in items:
                norm_task = _squash(item.task)
                existing = conn.execute(
                    "SELECT id, task, owner, done FROM items WHERE norm_task = ? AND lower(owner) = lower(?) "
                    "AND coalesce(due_date, '') = coalesce(?, '') LIMIT 1",
                    (norm_task, item.owner or "Unassigned", item.due_date),
                ).fetchone()
                if existing:
                    duplicates.append({
                        "task": item.task,
                        "owner": item.owner or "Unassigned",
                        "existing_id": existing["id"],
                        "existing_done": bool(existing["done"]),
                        "reason": "Same task, owner and due date already tracked",
                    })
                    continue
                item_cur = conn.execute(
                    "INSERT INTO items (note_id, task, norm_task, owner, due_date, due_text, priority, evidence, project, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (note_id, item.task, norm_task, item.owner or "Unassigned", item.due_date, item.due_text,
                     item.priority, item.evidence, item.project or project, created),
                )
                added.append({
                    "id": item_cur.lastrowid, "note_id": note_id, "task": item.task,
                    "owner": item.owner or "Unassigned", "due_date": item.due_date,
                    "due_text": item.due_text, "priority": item.priority, "done": False,
                    "evidence": item.evidence, "project": item.project or project,
                    "created_at": created, "completed_at": None, "note_title": title,
                })
            note = conn.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
        return _row_to_note(note), added, duplicates

    def list_items(self, status: str = "open") -> list[dict]:
        clauses = []
        if status == "open":
            clauses.append("i.done = 0")
        elif status == "done":
            clauses.append("i.done = 1")
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT i.*, n.title AS note_title, n.summary AS note_summary FROM items i "
                f"JOIN notes n ON n.id = i.note_id {where} ORDER BY i.id DESC",
                (),
            ).fetchall()
        return [_row_to_item(r) for r in rows]

    def get_item(self, item_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT i.*, n.title AS note_title FROM items i JOIN notes n ON n.id = i.note_id WHERE i.id = ?",
                (item_id,),
            ).fetchone()
        return _row_to_item(row) if row else None

    def update_item(self, item_id: int, changes: dict) -> dict | None:
        allowed = {"done", "due_date", "priority", "owner", "due_text"}
        fields = {k: v for k, v in changes.items() if k in allowed}
        if not fields:
            return self.get_item(item_id)
        if "done" in fields:
            fields["done"] = 1 if fields["done"] else 0
            fields["completed_at"] = _now() if fields["done"] else None
        sets = ", ".join(f"{name} = ?" for name in fields)
        values = list(fields.values()) + [item_id]
        with self._connect() as conn:
            conn.execute(f"UPDATE items SET {sets} WHERE id = ?", values)
        return self.get_item(item_id)

    def delete_item(self, item_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
            return cur.rowcount > 0

    def list_notes(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM notes ORDER BY id DESC").fetchall()
        return [_row_to_note(r) for r in rows]

    def counts(self) -> dict:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS total, SUM(CASE WHEN done = 0 THEN 1 ELSE 0 END) AS open, "
                "SUM(CASE WHEN done = 1 THEN 1 ELSE 0 END) AS done FROM items"
            ).fetchone()
            notes = conn.execute("SELECT COUNT(*) AS n FROM notes").fetchone()["n"]
        return {"items_total": row["total"] or 0, "items_open": row["open"] or 0,
                "items_done": row["done"] or 0, "notes": notes}
