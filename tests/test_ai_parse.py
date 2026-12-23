import json
import unittest
from datetime import date
from unittest import mock

from organiser import ai
from organiser.config import Settings

ANCHOR = date(2026, 12, 23)


def settings(**overrides):
    base = dict(provider="pollinations", ai_timeout=2.0)
    base.update(overrides)
    return Settings(**base)


class ParseExtractionTests(unittest.TestCase):
    def test_parses_fenced_json_and_cleans_fields(self):
        content = """```json
        {
          "summary": "The team agreed on the launch plan.",
          "action_items": [
            {"task": "Send the revised quote", "owner": "Thabo", "due_date": "2026-12-25", "due_text": "by Friday", "priority": "HIGH", "evidence": "Thabo will send it by Friday"},
            {"task": "Book the venue", "owner": "i", "due_date": null, "due_text": "tomorrow", "priority": "nonsense"},
            {"task": "", "owner": "Nobody"},
            {"nope": true},
            "not a dict"
          ],
          "decisions": ["Go with the cheaper tier", "Go with the cheaper tier", ""],
          "open_questions": ["Do we need staging?", null, 123]
        }
        ```"""
        ex = ai.parse_extraction(content, ANCHOR)
        self.assertEqual(ex.summary, "The team agreed on the launch plan.")
        self.assertEqual(len(ex.action_items), 2)
        first, second = ex.action_items
        self.assertEqual(first.task, "Send the revised quote")
        self.assertEqual(first.owner, "Thabo")
        self.assertEqual(first.due_date, "2026-12-25")
        self.assertEqual(first.priority, "high")
        self.assertEqual(second.owner, "Me")
        self.assertEqual(second.due_date, "2026-12-24")  # "tomorrow" resolved from due_text
        self.assertEqual(second.priority, "medium")
        self.assertEqual(ex.decisions, ["Go with the cheaper tier"])
        self.assertEqual(ex.open_questions, ["Do we need staging?", "123"])

    def test_resolves_due_text_when_model_omits_date(self):
        content = json.dumps({
            "summary": "x",
            "action_items": [{"task": "Send deck", "owner": "Thabo", "due_date": None, "due_text": "by next Friday", "priority": "medium"}],
        })
        ex = ai.parse_extraction(content, ANCHOR)  # Wed 23 Dec; next Friday is 1 Jan
        self.assertEqual(ex.action_items[0].due_date, "2027-01-01")

    def test_invalid_model_date_falls_back_to_null(self):
        content = json.dumps({
            "summary": "x",
            "action_items": [{"task": "Send deck", "owner": "Thabo", "due_date": "next fiscal quarter", "due_text": "soon", "priority": "medium"}],
        })
        ex = ai.parse_extraction(content, ANCHOR)
        self.assertIsNone(ex.action_items[0].due_date)
        self.assertEqual(ex.action_items[0].due_text, "soon")

    def test_overrides_wrong_model_calendar_dates(self):
        # Real model output seen during the build: "Friday" came back as 2026-12-26,
        # "on 8 Jan" as 2026-01-08 (past), and "ASAP" was given a calendar date.
        content = json.dumps({
            "summary": "Standup",
            "action_items": [
                {"task": "Send the quote", "owner": "Thabo", "due_text": "by Friday", "due_date": "2026-12-26", "priority": "high", "evidence": "Thabo will send the quote by Friday."},
                {"task": "Prepare the demo", "owner": "Me", "due_text": "on 8 Jan", "due_date": "2026-01-08", "priority": "medium", "evidence": "I'll prepare the demo on 8 Jan."},
                {"task": "Follow up on SSL", "owner": "Sipho", "due_text": "ASAP", "due_date": "2026-12-21", "priority": "high", "evidence": "Follow up ASAP."},
            ],
        })
        ex = ai.parse_extraction(content, date(2026, 12, 21))
        self.assertEqual(ex.action_items[0].due_date, "2026-12-25")
        self.assertEqual(ex.action_items[1].due_date, "2027-01-08")
        self.assertIsNone(ex.action_items[2].due_date)
        self.assertEqual(ex.action_items[2].due_text, "ASAP")

    def test_non_date_due_text_is_dropped(self):
        content = json.dumps({
            "summary": "x",
            "action_items": [{"task": "Send the NDA", "owner": "Speaker 2", "due_date": None, "due_text": "I need it for the vendor file", "priority": "medium"}],
        })
        ex = ai.parse_extraction(content, ANCHOR)
        self.assertIsNone(ex.action_items[0].due_date)
        self.assertIsNone(ex.action_items[0].due_text)

    def test_item_cap(self):
        items = [{"task": f"Task number {i}", "owner": "Thabo"} for i in range(60)]
        ex = ai.parse_extraction(json.dumps({"summary": "many", "action_items": items}), ANCHOR)
        self.assertEqual(len(ex.action_items), 30)

    def test_rejects_non_json_and_wrong_shapes(self):
        with self.assertRaises(ai.AIError):
            ai.parse_extraction("I am sorry, I cannot do that.", ANCHOR)
        with self.assertRaises(ai.AIError):
            ai.parse_extraction(json.dumps({"hello": "world"}), ANCHOR)
        with self.assertRaises(ai.AIError):
            ai.parse_extraction(json.dumps({"summary": "x", "action_items": "not a list"}), ANCHOR)
        with self.assertRaises(ai.AIError):
            ai.parse_extraction(json.dumps([1, 2, 3]), ANCHOR)

    def test_summary_fallback_when_missing(self):
        ex = ai.parse_extraction(json.dumps({"action_items": [{"task": "Send deck", "owner": "Me"}]}), ANCHOR)
        self.assertIn("1 action item", ex.summary)


class ExtractCallTests(unittest.TestCase):
    def test_prompt_contains_anchor_and_truncates_long_note(self):
        captured = {}

        def fake_chat(provider, messages, timeout, json_mode=True):
            captured["provider"] = provider.name
            captured["messages"] = messages
            return json.dumps({"summary": "ok", "action_items": [{"task": "Send deck", "owner": "Me"}]})

        long_text = "word " * 4000  # 20k chars
        with mock.patch.object(ai, "_chat", side_effect=fake_chat):
            ex = ai.extract(long_text, ANCHOR, settings())
        self.assertEqual(ex.engine, "pollinations")
        self.assertEqual(captured["provider"], "pollinations")
        user_msg = captured["messages"][1]["content"]
        self.assertIn("ANCHOR_DATE: 2026-12-23 (Wednesday)", user_msg)
        self.assertIn("[note truncated for the model]", user_msg)
        self.assertLess(len(user_msg), 13000)

    def test_chat_failure_raises_aierror(self):
        with mock.patch.object(ai, "_post_json", side_effect=ai.AIError("HTTP 500 boom")):
            with self.assertRaises(ai.AIError):
                ai.extract("hello", ANCHOR, settings())

    def test_auto_prefers_custom_endpoint_then_ollama_then_pollinations(self):
        custom = ai.resolve_provider(settings(provider="auto", ai_base_url="http://localhost:11434/v1"))
        self.assertEqual(custom.kind, "openai")
        self.assertFalse(custom.network)
        with mock.patch.object(ai, "_ollama_alive", return_value=False):
            remote = ai.resolve_provider(settings(provider="auto"))
        self.assertEqual(remote.name, "pollinations")
        with mock.patch.object(ai, "_ollama_alive", return_value=True):
            local = ai.resolve_provider(settings(provider="auto"))
        self.assertEqual(local.name, "ollama")
        self.assertIsNone(ai.resolve_provider(settings(provider="offline")))

    def test_answer_uses_non_json_mode(self):
        captured = {}

        def fake_chat(provider, messages, timeout, json_mode=True):
            captured["json_mode"] = json_mode
            captured["messages"] = messages
            return "We went with the cheaper tier [Standup]."

        excerpts = [{"title": "Standup", "text": "We decided to go with the cheaper hosting tier.", "created_at": "2026-12-21T10:00:00+00:00"}]
        with mock.patch.object(ai, "_chat", side_effect=fake_chat):
            answer, engine = ai.answer("What did we decide about hosting?", excerpts, settings())
        self.assertFalse(captured["json_mode"])
        self.assertIn("cheaper tier", answer)
        self.assertEqual(engine, "pollinations")
        self.assertIn("Standup", captured["messages"][1]["content"])


if __name__ == "__main__":
    unittest.main()
