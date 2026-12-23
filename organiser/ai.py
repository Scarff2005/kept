from __future__ import annotations

import json
import re
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date

from .config import Settings
from .dates import contains_vague_due, parse_due
from .models import ActionItem, Extraction, clean_owner, clean_priority

POLLINATIONS_BASE = "https://text.pollinations.ai/openai"
OLLAMA_BASE = "http://127.0.0.1:11434"
MAX_NOTE_CHARS = 12000
MAX_ITEMS = 30


class AIError(Exception):
    """Any failure calling or interpreting the model. Callers fall back to the offline engine."""


@dataclass(frozen=True)
class Provider:
    name: str          # ollama | pollinations | openai
    kind: str          # ollama | openai
    base_url: str
    model: str
    api_key: str = ""
    network: bool = False


def _ollama_alive(base_url: str, timeout: float = 1.0) -> bool:
    try:
        with urllib.request.urlopen(base_url.rstrip("/") + "/api/tags", timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def resolve_provider(settings: Settings) -> Provider | None:
    configured = (settings.provider or "auto").lower()
    if configured == "offline":
        return None
    if configured == "ollama":
        base = settings.ai_base_url or OLLAMA_BASE
        return Provider("ollama", "ollama", base, settings.ai_model or "llama3.2")
    if configured == "pollinations":
        return Provider("pollinations", "openai", settings.ai_base_url or POLLINATIONS_BASE, settings.ai_model or "openai", network=True)
    if configured == "openai":
        return Provider(
            "openai", "openai", settings.ai_base_url or "https://api.openai.com/v1",
            settings.ai_model or "gpt-4o-mini", settings.ai_api_key, network=True,
        )
    # auto: custom endpoint > local Ollama > free hosted Pollinations endpoint
    if settings.ai_base_url:
        base_url = settings.ai_base_url
        is_local = "localhost" in base_url or "127.0.0.1" in base_url
        return Provider("openai", "openai", base_url, settings.ai_model or "gpt-4o-mini", settings.ai_api_key, network=not is_local)
    if _ollama_alive(settings.ai_base_url or OLLAMA_BASE):
        return Provider("ollama", "ollama", settings.ai_base_url or OLLAMA_BASE, settings.ai_model or "llama3.2")
    return Provider("pollinations", "openai", POLLINATIONS_BASE, settings.ai_model or "openai", network=True)


def describe(settings: Settings) -> dict:
    provider = resolve_provider(settings)
    if provider is None:
        return {"configured": settings.provider, "engine": "offline-heuristic", "model": None, "model_ready": False}
    return {"configured": settings.provider, "engine": provider.name, "model": provider.model, "model_ready": True}


def _post_json(url: str, payload: dict, headers: dict, timeout: float) -> dict:
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json", "Accept": "application/json", **headers,
    })
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            raw = resp.read(2_000_000)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read(300).decode("utf-8", "replace")
        except Exception:
            pass
        raise AIError(f"model endpoint returned HTTP {exc.code}: {detail[:200]}") from exc
    except (urllib.error.URLError, socket.timeout, TimeoutError, OSError) as exc:
        raise AIError(f"model endpoint unreachable: {exc}") from exc
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AIError("model endpoint returned non-JSON response") from exc


def _chat(provider: Provider, messages: list[dict], timeout: float, json_mode: bool = True) -> str:
    if provider.kind == "ollama":
        url = provider.base_url.rstrip("/") + "/api/chat"
        payload = {
            "model": provider.model, "messages": messages, "stream": False,
            "options": {"temperature": 0.1, "num_predict": 1400},
        }
        if json_mode:
            payload["format"] = "json"
        data = _post_json(url, payload, {}, timeout)
        content = (data.get("message") or {}).get("content")
        if not isinstance(content, str) or not content.strip():
            raise AIError("model returned an empty response")
        return content

    url = provider.base_url.rstrip("/")
    if not url.endswith("/chat/completions"):
        url += "/chat/completions"
    headers = {"Authorization": f"Bearer {provider.api_key}"} if provider.api_key else {}
    payload = {"model": provider.model, "messages": messages, "temperature": 0.1, "max_tokens": 1400}
    if not json_mode:
        data = _post_json(url, payload, headers, timeout)
    else:
        try:
            data = _post_json(url, {**payload, "response_format": {"type": "json_object"}}, headers, timeout)
        except AIError as exc:
            if "HTTP 400" not in str(exc) and "HTTP 422" not in str(exc):
                raise
            data = _post_json(url, payload, headers, timeout)
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise AIError("model response did not contain a message") from exc
    if not isinstance(content, str) or not content.strip():
        raise AIError("model returned an empty response")
    return content


EXTRACTION_SYSTEM_PROMPT = """You are the extraction engine for Kept, a personal action tracker.
Turn messy notes into a short summary and a single strict JSON object.

Rules:
- Only use information explicitly present in the notes. Never invent tasks, owners, dates, decisions or questions.
- Resolve relative dates against the ANCHOR_DATE in the user message. Dates without a year use the anchor year; if that date would be before the anchor, use the following year.
- due_date must be YYYY-MM-DD or null. Put the original wording in due_text. If a due phrase cannot be resolved to a real calendar date, set due_date to null and keep the phrase in due_text.
- owner is the named person responsible, "Me" for a first-person commitment with no name, or "Unassigned" when nobody is given.
- priority: "high" if urgent, ASAP, due today or tomorrow, or a blocker; "low" if optional, whenever or no rush; otherwise "medium".
- Ignore small talk, greetings, logistics chatter and anything that is not an action item, decision or open question.
- evidence is a short verbatim quote from the notes for each action item.
- Return ONLY valid JSON, no markdown fences, matching this shape:
{"summary":"2-3 sentence summary","action_items":[{"task":"imperative task","owner":"name or Me or Unassigned","due_date":"YYYY-MM-DD or null","due_text":"original phrase or null","priority":"high|medium|low","evidence":"short quote"}],"decisions":["..."],"open_questions":["..."]}"""


def _strip_json(content: str) -> str:
    text = content.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.DOTALL | re.IGNORECASE)
    if fence:
        text = fence.group(1).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise AIError("model did not return a JSON object")
    return text[start:end + 1]


def _as_str(value, limit: int) -> str | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        value = str(value)
    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.split()).strip()
    if not cleaned:
        return None
    return cleaned[:limit]


def _as_str_list(value, limit_each: int = 240, limit_count: int = 8) -> list[str]:
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for entry in value[:limit_count * 2]:
        text = _as_str(entry, limit_each)
        if text and text not in out:
            out.append(text)
        if len(out) >= limit_count:
            break
    return out


def parse_extraction(content: str, today: date) -> Extraction:
    try:
        data = json.loads(_strip_json(content))
    except json.JSONDecodeError as exc:
        raise AIError("model JSON could not be parsed") from exc
    if not isinstance(data, dict):
        raise AIError("model JSON was not an object")
    if "summary" not in data and "action_items" not in data:
        raise AIError("model JSON had neither summary nor action_items")
    raw_items = data.get("action_items", [])
    if raw_items is None:
        raw_items = []
    if not isinstance(raw_items, list):
        raise AIError("model action_items was not a list")

    items: list[ActionItem] = []
    for raw in raw_items[:MAX_ITEMS]:
        if not isinstance(raw, dict):
            continue
        task = _as_str(raw.get("task"), 240)
        if not task or len(task) < 3:
            continue
        due_text = _as_str(raw.get("due_text"), 80)
        evidence = _as_str(raw.get("evidence"), 300)
        if evidence and evidence.startswith('"') and evidence.endswith('"'):
            evidence = evidence.strip('"')

        raw_due = _as_str(raw.get("due_date"), 40)
        model_due = None
        if raw_due:
            try:
                model_due = date.fromisoformat(raw_due).isoformat()
            except ValueError:
                model_due = None
        due_date = model_due

        # Cross-check model dates against the deterministic parser. A model can name a
        # valid-looking but wrong calendar date ("Friday" as 26 Dec, "8 Jan" in the past year),
        # so the regex parser anchored on today wins whenever it can resolve the phrase.
        det_date, det_phrase = None, None
        if due_text:
            det_date, det_phrase = parse_due(due_text, today)
            if det_date:
                due_date = det_date
            elif contains_vague_due(due_text):
                due_date = None
        elif evidence:
            det_date, det_phrase = parse_due(evidence, today)
            if det_date:
                due_date = det_date
            elif contains_vague_due(evidence):
                due_date = None
        if due_date and not due_text:
            due_text = det_phrase or model_due
        if due_date is None and due_text and not contains_vague_due(due_text):
            # Drop phrases the model put in due_text that are not dates at all
            # (seen in testing: "I need it for the vendor file").
            if parse_due(due_text, today)[0] is None:
                due_text = None
        items.append(ActionItem(
            task=task,
            owner=clean_owner(_as_str(raw.get("owner"), 60)),
            due_date=due_date,
            due_text=due_text,
            priority=clean_priority(_as_str(raw.get("priority"), 20)),
            evidence=evidence,
        ))
    summary = _as_str(data.get("summary"), 500) or f"{len(items)} action item{'s' if len(items) != 1 else ''} extracted."
    return Extraction(
        summary=summary,
        action_items=items,
        decisions=_as_str_list(data.get("decisions")),
        open_questions=_as_str_list(data.get("open_questions")),
        engine="model",
    )


def extract(text: str, today: date, settings: Settings) -> Extraction:
    provider = resolve_provider(settings)
    if provider is None:
        raise AIError("model provider disabled")
    clipped = (text or "")[:MAX_NOTE_CHARS]
    if len(text or "") > MAX_NOTE_CHARS:
        clipped += "\n[note truncated for the model]"
    messages = [
        {"role": "system", "content": EXTRACTION_SYSTEM_PROMPT},
        {"role": "user", "content": f"ANCHOR_DATE: {today.isoformat()} ({today.strftime('%A')})\n\nNOTES:\n\"\"\"\n{clipped}\n\"\"\""},
    ]
    content = _chat(provider, messages, settings.ai_timeout)
    extraction = parse_extraction(content, today)
    extraction.engine = provider.name
    return extraction


def answer(question: str, excerpts: list[dict], settings: Settings) -> tuple[str, str]:
    """Answer a question grounded only in retrieved note excerpts. Returns (answer, engine)."""
    provider = resolve_provider(settings)
    if provider is None:
        raise AIError("model provider disabled")
    context_blocks = []
    for i, ex in enumerate(excerpts[:4], start=1):
        context_blocks.append(f"[{i}] {ex['title']} ({ex.get('created_at', '')[:10]})\n{ex['text'][:1400]}")
    messages = [
        {"role": "system", "content": (
            "You answer questions about the user's own notes. Use ONLY the numbered excerpts provided. "
            "If the excerpts do not contain the answer, say you could not find it in the notes. "
            "Be direct, cite note titles in square brackets, and keep the answer under 120 words. Plain text, no markdown."
        )},
        {"role": "user", "content": "EXCERPTS:\n" + "\n\n".join(context_blocks) + f"\n\nQUESTION: {question.strip()[:500]}"},
    ]
    content = _chat(provider, messages, settings.ai_timeout, json_mode=False)
    if len(content) > 2000:
        content = content[:2000].rstrip() + "..."
    return content.strip(), provider.name
