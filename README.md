# Kept

![Kept running locally, with extracted action items, priorities and due dates](docs/screenshot.png)

Messy notes in. One action list out.

Kept turns meeting notes, voice-note transcripts, chat dumps and any other messy text into a short summary and a list of action items, with an owner and a due date wherever the text gives one. Every action item lands in one tracker, deduplicated across notes, so you can see what is due, what is done and what matters most.

Built as the mini project for The Innoverse Junior Developer application (2027).

## What it does

- **Reads messy input**: bulleted meeting notes, numbered actions, speaker-labelled voice transcripts, chat exports and free text.
- **Extracts the useful parts**: a 2 to 3 sentence summary, action items, decisions and open questions.
- **Attributes owners and due dates only from the text**: a named owner, "Me" for a first-person commitment, or "Unassigned". Relative phrases ("tomorrow", "by Friday", "next week", "end of month", "8 Jan", "30/12", "in 3 days") resolve to calendar dates. Vague phrases such as "ASAP" stay as text with no invented date.
- **Keeps one action list**: open, done and all filters, plus a project filter.
- **Deduplicates across notes**: the same task, owner and due date is not added twice. It is reported as already tracked with a link to the existing item.
- **Plans the day**: Today's plan groups open items into Overdue, Today, Next 7 days, High priority with no near date, Later and Unscheduled.
- **Answers questions about past notes**: "Ask notes" retrieves relevant notes and either asks the configured model to answer from those excerpts only, or gives a keyword-grounded answer offline. Sources are listed.
- **Never loses a note when the model fails**: if the model is unreachable, rate limited or returns bad JSON, the note is still saved through a deterministic fallback extractor and the result is labelled clearly.

## Quick start

Requires Python 3.11 or newer.

**Fastest on Windows: double-click `Start Kept.cmd` in this folder** (or the Kept shortcut on the Desktop). It prepares the local environment if needed, starts the server at `http://127.0.0.1:8765`, opens that address in your browser, and keeps running until you close the window. Double-clicking again while it is already running just reopens the browser.

Windows (PowerShell, manual):

```powershell
cd kept
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python run.py
```

Or run the helper:

```powershell
.\run.ps1
```

macOS / Linux:

```bash
cd kept
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python run.py
```

Open http://127.0.0.1:8000 and paste one of the files in `samples/`. Stop the server with Ctrl+C.

Run the tests (no network needed):

```bash
python -m unittest discover -s tests
```

39 tests cover date parsing, the offline extractor on all three samples, model JSON parsing and validation, deduplication, the API lifecycle, ranking and fallbacks.

## AI providers

Kept works with any OpenAI-compatible chat endpoint, local Ollama, a free hosted endpoint, or no model at all. Configure it with environment variables or a `.env` file in the project root (see `.env.example`; `.env` is gitignored).

| Variable | Values | Default |
|---|---|---|
| `KEPT_AI_PROVIDER` | `auto`, `ollama`, `pollinations`, `openai`, `offline` | `auto` |
| `KEPT_AI_BASE_URL` | Any OpenAI-compatible base URL, for example `http://127.0.0.1:11434/v1` or `https://api.openai.com/v1` | empty |
| `KEPT_AI_API_KEY` | Key for your endpoint, if it needs one | empty |
| `KEPT_AI_MODEL` | Model name | `llama3.2` for Ollama, `openai` for Pollinations, `gpt-4o-mini` for generic OpenAI-compatible |
| `KEPT_AI_TIMEOUT` | Seconds to wait for the model | `45` |
| `KEPT_DB` | Path to the SQLite file | `data/kept.db` |
| `KEPT_PORT` | Port for the local server | `8000` |

What `auto` does, in order:

1. If `KEPT_AI_BASE_URL` is set, use that endpoint with your key and model.
2. Else if Ollama is answering on `http://127.0.0.1:11434`, use it with `llama3.2` (or `KEPT_AI_MODEL`).
3. Else use the free Pollinations OpenAI-compatible endpoint at `https://text.pollinations.ai/openai`. No API key is needed. During testing the free tier allowed about one request every 45 seconds per network, so rapid back-to-back notes will fall back to the offline engine until the window resets.
4. On any failure (network, timeout, rate limit, bad JSON, invalid shape), that note falls back to the offline engine and the result badge says so.

To run completely offline, set `KEPT_AI_PROVIDER=offline`. No note text leaves the machine in that mode. With `pollinations` or `openai`, the note text is sent to that provider to be processed. Ollama runs locally. No API keys are stored in this repository; put them in `.env`.

## Using it

1. Paste notes into the box on the left. Title and project are optional.
2. Select **Organise notes**. The right panel fills with the summary, new action items, decisions and open questions. Items that were already tracked are listed as duplicates instead of being added again.
3. In **Action list**, tick items off, delete them, or filter by status and project.
4. In **Today's plan**, see what matters most now. Overdue items come first, then today, the next 7 days, and anything marked high priority. Done items drop out.
5. In **Ask notes**, ask something like "What did we decide about hosting?". The answer names its sources.

Sample note sets in `samples/`:

- `notes_1_standup.txt`: bulleted standup with named owners, a relative date, an ASAP item, a decision, an open question and a "nice to have".
- `notes_2_voice_note.txt`: time-stamped, two-speaker transcript with first-person commitments, a polite request, an agreement and a numeric date.
- `notes_3_whatsapp_dump.txt`: chat export with @mentions, a reminder, a decision, a question and a month-end deadline.

Both engines are tested against these. The offline extractor finds 6, 6 and 5 action items respectively. With the model enabled, phrasing and summaries improve, and the deterministic date check keeps the dates honest.

## How it works

```text
static/index.html + app.js + styles.css
                |
                v
FastAPI routes (organiser/api.py)
                |
                v
OrganiserService (organiser/service.py)
   |            |                 |
   v            v                 v
ai.py       heuristics.py      dates.py + retrieval.py
(model)     (offline fallback)  (deterministic date parsing, keyword retrieval)
                |
                v
Repository (organiser/storage.py)  ->  SQLite data/kept.db
```

| File | Purpose |
|---|---|
| `run.py` | Entry point for `python run.py` |
| `organiser/api.py` | FastAPI app factory, static frontend, JSON endpoints, request validation |
| `organiser/service.py` | Use cases: add note, list items, update, delete, plan, ask, stats |
| `organiser/ai.py` | Provider resolution, model prompts, HTTP calls, strict JSON parsing and date cross-check |
| `organiser/heuristics.py` | Deterministic extractor used offline and as the fallback |
| `organiser/dates.py` | Relative and absolute due-date parsing anchored on today |
| `organiser/retrieval.py` | Keyword scoring to pick which notes to answer from |
| `organiser/storage.py` | SQLite schema, transactions, deduplication on insert |
| `organiser/models.py` | Shared dataclasses and field cleaning |
| `organiser/config.py` | Settings from environment and optional `.env` |
| `static/` | No-build frontend: HTML, CSS, vanilla JavaScript |
| `samples/` | Three test note sets included in the repo |
| `tests/` | 39 unittest tests, including FastAPI TestClient flows |

API endpoints: `POST /api/notes` (extract and save), `GET /api/items`, `PATCH /api/items/{id}`, `DELETE /api/items/{id}`, `GET /api/plan`, `POST /api/ask`, `GET /api/stats`, `GET /api/health`. Interactive docs are at `/api/docs`.

### The model contract

The model is asked for one JSON object:

```json
{
  "summary": "2-3 sentence summary",
  "action_items": [
    {
      "task": "imperative task",
      "owner": "name or Me or Unassigned",
      "due_date": "YYYY-MM-DD or null",
      "due_text": "original phrase or null",
      "priority": "high | medium | low",
      "evidence": "short quote from the notes"
    }
  ],
  "decisions": ["..."],
  "open_questions": ["..."]
}
```

Validation is deliberately strict:

- Inputs are capped at 20,000 characters in the API and 12,000 characters sent to the model.
- A note yields at most 30 action items.
- Fenced JSON is tolerated; anything that is not a JSON object with the right shapes is rejected and triggers the offline fallback.
- Owners are normalised ("i" becomes "Me", "tbd" becomes "Unassigned").
- Priorities are clamped to high, medium or low.
- Dates are cross-checked, see below.

## Decisions and why

- **SQLite through the standard library, no ORM.** The whole data model is two tables. `sqlite3` keeps the dependency list to FastAPI and uvicorn, and transactions are easy to reason about.
- **The model does language; code does dates.** Models are good at reading messy prose and bad at calendar arithmetic. Date phrases are parsed deterministically and override valid-looking but wrong model dates.
- **Fail soft on extraction, never fail the note.** A model outage or rate limit should not lose what the user pasted. The offline extractor always runs as a fallback, and the UI states which engine handled the note.
- **High precision offline extractor.** The rule-based extractor only fires on clear signals (modal verbs, "Name to do X", "please", "remind me", action prefixes). It will miss subtle commitments, which is acceptable for a fallback, and it never invents an owner or a date.
- **Dedupe key: normalised task + owner + due date.** Re-pasting the same note adds nothing. The same task with a new due date is treated as a new commitment, so changed deadlines are visible. The UI reports skipped duplicates with a link to the existing item.
- **Ranking is explainable.** Overdue beats today, today beats the next 7 days, dates beat no date, high beats medium beats low, and done items always sink. No hidden scoring.
- **No accounts, single user, bound to localhost by default.** Matches the brief's local tool scope. The data file stays out of git.
- **Small vanilla frontend.** No build step, no node_modules. The reviewer can read every line, and the app starts in seconds.
- **Provider order in `auto`.** Local Ollama first (private), then the free hosted endpoint (zero setup), then offline. A custom endpoint in `.env` takes priority for anyone with a key.

## How I used AI to build it

I used an AI coding assistant in OpenCode as a pair builder, and I used the product's own model integration during testing.

- I turned the brief into a concrete spec: extraction fields, dedupe rule, plan buckets, API routes, local-first provider options and a UI that works on a phone.
- The assistant scaffolded most of the code: FastAPI routes, service and repository layers, the date parser, the offline extractor, the frontend and the tests. I reviewed the parts that mattered for the brief, especially date handling, dedupe and what happens when the model is wrong.
- I ran the test suite and the live app, including real model calls against the Pollinations endpoint and browser checks of capture, plan and ask flows. The AI got things wrong along the way; the important one is written up below and pinned by tests.
- The product itself uses AI for what AI is good at (reading notes, summarising, answering questions over excerpts) and keeps deterministic code responsible for dates, dedupe, ranking and storage.

I did not write every line by hand. I understand what every file does, the tests show it runs, and the next section is a bug the AI introduced that the process caught.

## One place the AI got it wrong, and what I did about it

During live testing against the Pollinations model with the anchor date set to Monday 21 December 2026, the model returned:

- `due_date: "2026-12-26"` for "by Friday". Friday that week was the 25th, not the 26th.
- `due_date: "2026-01-08"` for "on 8 Jan". That is in the past; the next 8 January is 2027.
- `due_text: "I need it for the vendor file"` for an item with no date at all.

All three values were syntactically valid JSON and valid ISO dates, so schema validation alone would have shipped them straight into the tracker.

The fix: after parsing the model JSON, any date phrase is re-checked with the deterministic parser anchored on today. When the parser can resolve the phrase, its date wins (`2026-12-25` and `2027-01-08` in the examples above). Vague words like "ASAP" stay without a date. A `due_text` that is neither a resolvable date nor a vague date word is dropped. The rules are covered by `test_overrides_wrong_model_calendar_dates` and `test_non_date_due_text_is_dropped`.

The same testing showed two softer model habits: it sometimes drops an item, and once copied a decision into the action list as well. In a 23 December 2026 live run on `notes_1_standup.txt` the model returned 4 of the 6 action items, omitting the low-priority "nice to have" and the boardroom reminder. Those are left visible rather than hidden: the offline engine finds all 6 items on the same note and remains one setting away (`KEPT_AI_PROVIDER=offline`) if the model is rate limited or misses something, and the user can delete or re-add items in one click.

## What I would improve with more time

- **A live deployed demo with sign-in.** Local run steps are here, but a public URL would let the reviewer try it in one click. I would add simple accounts, row-level ownership and Postgres for hosting.
- **Better retrieval for Ask notes.** Keyword scoring is transparent and has zero dependencies, but it misses paraphrases. Embeddings over notes plus a re-rank step would fix that.
- **Model failover and retries.** Queue retries for rate-limited free endpoints, allow a fallback list of providers per request, and cache recent extractions.
- **Smarter review of model output.** Flag low-confidence items, highlight the evidence quote on hover, and let the user merge two items for the same task with different due dates.
- **Recurring tasks, snooze and inline editing.** I kept editing to done, delete and date or priority through the API; an inline editor and quick snooze would make daily use better.
- **Calendar export.** An `.ics` export of due items, or a subscribe link.
- **A stronger offline summary.** The offline summary currently uses the note's first context sentences plus counts; extractive summarisation would read better.
- **More automated checks.** Add Playwright browser tests, a lint step and a GitHub Actions workflow; the unittest suite already runs in under a second.
- **A short demo video.** Optional in the brief; a 2 minute walkthrough of capture, fallback and plan would round it out.

## Privacy and secrets

- No API keys, credentials or personal data are in this repository.
- `.env` and `data/` are gitignored. The database file is created on first run and never committed.
- The sample notes are fictional.
- Set `KEPT_AI_PROVIDER=offline` or run Ollama to keep note text on your machine.
