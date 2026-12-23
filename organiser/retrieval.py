from __future__ import annotations

import re

STOPWORDS = {
    "the", "and", "for", "are", "but", "not", "you", "all", "any", "can", "had", "her",
    "was", "one", "our", "out", "what", "when", "who", "how", "why", "did", "does", "done",
    "have", "has", "with", "this", "that", "from", "they", "them", "then", "than", "into",
    "about", "there", "their", "which", "would", "could", "should", "will", "was", "were",
    "been", "being", "some", "more", "most", "very", "just", "also", "like", "need", "needs",
    "tell", "show", "find", "give", "list", "notes", "note", "said", "says", "after", "before",
    "today", "yesterday", "tomorrow", "please", "thanks", "okay", "yeah",
}


def tokens(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    out: list[str] = []
    for word in words:
        if word in STOPWORDS:
            continue
        if len(word) < 3 and not word.isdigit():
            continue
        out.append(word)
    return list(dict.fromkeys(out))


def _contains(haystack_words: set[str], token: str) -> bool:
    if token in haystack_words:
        return True
    if len(token) >= 4:
        for word in haystack_words:
            if len(word) >= 4 and (word.startswith(token) or token.startswith(word)):
                return True
    return False


def score_notes(question: str, notes: list[dict], items: list[dict], limit: int = 3) -> list[dict]:
    query = tokens(question)
    if not query:
        return []
    by_note: dict[int, list[dict]] = {}
    for item in items:
        by_note.setdefault(item["note_id"], []).append(item)

    scored: list[tuple[float, dict]] = []
    for note in notes:
        title_words = set(tokens(note.get("title", "") + " " + (note.get("project") or "")))
        body_words = set(tokens(note.get("raw_text", "") + " " + note.get("summary", "")))
        item_text = " ".join(
            f"{i['task']} {i.get('owner', '')} {i.get('project') or ''} {i.get('due_text') or ''}"
            for i in by_note.get(note["id"], [])
        )
        item_words = set(tokens(item_text))
        score = 0.0
        for token in query:
            if _contains(title_words, token):
                score += 3.0
            if _contains(body_words, token):
                score += 1.0
            if _contains(item_words, token):
                score += 1.5
        if score > 0:
            scored.append((score, note))

    scored.sort(key=lambda pair: (-pair[0], -pair[1]["id"]))
    top = scored[:limit]
    if not top:
        return []
    best = top[0][0]
    results = []
    for score, note in top:
        if score < best * 0.34 and len(results) >= 1:
            continue
        item_lines = [
            f"- {i['task']} (owner: {i['owner']}, due: {i['due_date'] or i.get('due_text') or 'none'}, "
            f"priority: {i['priority']}, {'done' if i['done'] else 'open'})"
            for i in by_note.get(note["id"], [])
        ]
        excerpt = note.get("raw_text", "")[:2400]
        if item_lines:
            excerpt += "\nExtracted action items:\n" + "\n".join(item_lines)
        results.append({
            "note_id": note["id"],
            "title": note["title"],
            "project": note.get("project"),
            "created_at": note.get("created_at", ""),
            "text": excerpt,
        })
    return results
