import os
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from organiser import ai
from organiser.api import create_app
from organiser.config import Settings
from organiser.models import ActionItem, Extraction

SAMPLES = Path(__file__).resolve().parent.parent / "samples"


def sample(name):
    return (SAMPLES / name).read_text(encoding="utf-8")


class ApiFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = Settings(db_path=os.path.join(self.tmp.name, "test.db"), provider="offline")
        self.app = create_app(settings=self.settings)
        self.client = TestClient(self.app)

    def tearDown(self):
        self.tmp.cleanup()

    def test_index_and_health(self):
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("kept", page.text.lower())
        health = self.client.get("/api/health").json()
        self.assertEqual(health["engine"], "offline-heuristic")
        self.assertEqual(self.client.get("/favicon.svg").status_code, 200)
        self.assertEqual(self.client.get("/static/app.js").status_code, 200)

    def test_full_note_lifecycle(self):
        res = self.client.post("/api/notes", json={
            "text": sample("notes_1_standup.txt"), "title": "Monday standup", "project": "Website rebuild",
        })
        self.assertEqual(res.status_code, 200, res.text)
        data = res.json()
        self.assertEqual(data["engine"], "offline-heuristic")
        self.assertEqual(len(data["action_items"]), 6)
        self.assertEqual(data["duplicates"], [])
        self.assertEqual(data["note"]["title"], "Monday standup")
        self.assertEqual(data["note"]["engine"], "offline-heuristic")
        self.assertTrue(data["summary"])
        self.assertEqual(len(data["decisions"]), 1)
        self.assertEqual(len(data["open_questions"]), 1)
        self.assertIsNone(data["fallback_reason"])

        listing = self.client.get("/api/items").json()
        self.assertEqual(len(listing["items"]), 6)
        self.assertEqual(listing["projects"], ["Website rebuild"])
        self.assertIn("Thabo", listing["owners"])
        self.assertIn("Unassigned", listing["owners"])
        self.assertTrue(all(item["project"] == "Website rebuild" for item in listing["items"]))
        # Sorted by priority: high/soon items first.
        self.assertEqual(listing["items"][0]["priority"], "high")

        # Re-posting the same note does not duplicate anything.
        again = self.client.post("/api/notes", json={
            "text": sample("notes_1_standup.txt"), "title": "Monday standup", "project": "Website rebuild",
        }).json()
        self.assertEqual(again["action_items"], [])
        self.assertEqual(len(again["duplicates"]), 6)
        self.assertEqual(len(self.client.get("/api/items").json()["items"]), 6)

        # Same task with a different due date is treated as a new commitment.
        changed = self.client.post("/api/notes", json={
            "text": "Thabo will send the client the revised quote by Monday.",
            "title": "Follow-up", "project": "Website rebuild",
        }).json()
        self.assertEqual(len(changed["action_items"]), 1)
        self.assertNotEqual(changed["action_items"][0]["due_date"], "2026-12-25")

        # Second sample without title or project gets a default title.
        voice = self.client.post("/api/notes", json={"text": sample("notes_2_voice_note.txt")}).json()
        self.assertTrue(voice["note"]["title"])
        self.assertEqual(len(voice["action_items"]), 6)

        # Tick one off.
        first_id = listing["items"][0]["id"]
        patched = self.client.patch(f"/api/items/{first_id}", json={"done": True})
        self.assertEqual(patched.status_code, 200)
        self.assertTrue(patched.json()["done"])
        self.assertIsNotNone(patched.json()["completed_at"])
        self.assertEqual(len(self.client.get("/api/items?status=open").json()["items"]), 12)
        self.assertEqual(len(self.client.get("/api/items?status=done").json()["items"]), 1)
        self.assertEqual(len(self.client.get("/api/items?status=all").json()["items"]), 13)

        # Reopen clears completed_at.
        reopened = self.client.patch(f"/api/items/{first_id}", json={"done": False}).json()
        self.assertFalse(reopened["done"])
        self.assertIsNone(reopened["completed_at"])

        # Manual date and priority edit.
        edited = self.client.patch(f"/api/items/{first_id}", json={"due_date": "2027-01-05", "priority": "low"}).json()
        self.assertEqual(edited["due_date"], "2027-01-05")
        self.assertEqual(edited["priority"], "low")
        self.assertEqual(edited["due_state"], "later")

        # Filters and stats.
        project_items = self.client.get("/api/items?project=Website%20rebuild").json()["items"]
        self.assertEqual(len(project_items), 7)
        stats = self.client.get("/api/stats").json()
        self.assertEqual(stats["items_total"], 13)
        self.assertEqual(stats["items_open"], 13)
        self.assertEqual(stats["items_done"], 0)
        self.assertEqual(stats["notes"], 4)
        self.assertIn("overdue", stats)
        self.assertIsInstance(stats["overdue"], int)

        plan = self.client.get("/api/plan").json()
        keys = {g["key"] for g in plan["groups"]}
        self.assertTrue(keys)
        self.assertTrue(keys.issubset({"overdue", "today", "week", "high", "later", "unscheduled"}))
        self.assertEqual(plan["open_count"], 13)

        answer = self.client.post("/api/ask", json={"question": "What did we decide about the hosting tier?"}).json()
        self.assertEqual(answer["engine"], "offline-retrieval")
        self.assertIn("Monday standup", answer["sources"])
        self.assertIn("cheaper hosting tier", answer["answer"])

        nothing = self.client.post("/api/ask", json={"question": "zzzqqq unknownword"}).json()
        self.assertEqual(nothing["engine"], "none")
        self.assertEqual(nothing["sources"], [])

        deleted = self.client.delete(f"/api/items/{first_id}")
        self.assertEqual(deleted.status_code, 200)
        self.assertTrue(deleted.json()["deleted"])
        self.assertEqual(self.client.delete(f"/api/items/{first_id}").status_code, 404)

    def test_validation_and_not_found(self):
        self.assertEqual(self.client.post("/api/notes", json={"text": ""}).status_code, 422)
        self.assertEqual(self.client.post("/api/notes", json={"text": "x" * 20001}).status_code, 422)
        self.assertEqual(self.client.get("/api/items?status=bogus").status_code, 422)
        self.assertEqual(self.client.patch("/api/items/9999", json={"done": True}).status_code, 404)
        self.assertEqual(self.client.delete("/api/items/9999").status_code, 404)

        created = self.client.post("/api/notes", json={"text": "Thabo will send the report by Friday."}).json()
        item_id = created["action_items"][0]["id"]
        self.assertEqual(self.client.patch(f"/api/items/{item_id}", json={"due_date": "tomorrow"}).status_code, 400)
        self.assertEqual(self.client.patch(f"/api/items/{item_id}", json={"priority": "urgent"}).status_code, 400)
        self.assertEqual(self.client.post("/api/ask", json={"question": "   "}).status_code, 400)

    def test_default_title_from_first_line(self):
        data = self.client.post("/api/notes", json={
            "text": "Client call with Brightline\n\nThabo will send the proposal by Friday.",
        }).json()
        self.assertEqual(data["note"]["title"], "Client call with Brightline")

    def test_blank_note_rejected_by_service(self):
        from organiser.service import OrganiserService
        service = OrganiserService(self.app.state.service.repo, self.settings)
        with self.assertRaises(ValueError):
            service.add_note("   ")


class ExtractorInjectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "test.db")

    def tearDown(self):
        self.tmp.cleanup()

    def test_model_extractor_result_is_saved_with_its_engine(self):
        def fake_extract(text, today):
            return Extraction(
                summary="Model summary.",
                action_items=[
                    ActionItem(task="Send the proposal", owner="Thabo", due_date="2027-01-15", priority="high"),
                    ActionItem(task="Send the proposal", owner="Thabo", due_date="2027-01-15", priority="high"),
                ],
                decisions=["Ship phase one first"],
                open_questions=[],
                engine="fake-model",
            )

        app = create_app(settings=Settings(db_path=self.db, provider="pollinations"), extractor=fake_extract)
        client = TestClient(app)
        data = client.post("/api/notes", json={"text": "anything", "title": "Call"}).json()
        self.assertEqual(data["engine"], "fake-model")
        self.assertEqual(data["note"]["engine"], "fake-model")
        self.assertEqual(len(data["action_items"]), 1)  # duplicates inside one note collapsed on save
        self.assertEqual(data["duplicates"][0]["task"], "Send the proposal")
        self.assertEqual(client.get("/api/health").json()["engine"], "pollinations")

    def test_model_failure_falls_back_to_offline_engine(self):
        def broken_extract(text, today):
            raise ai.AIError("simulated timeout")

        app = create_app(settings=Settings(db_path=self.db, provider="pollinations"), extractor=broken_extract)
        client = TestClient(app)
        data = client.post("/api/notes", json={"text": "Thabo will send the report by Friday."}).json()
        self.assertEqual(data["engine"], "offline-fallback")
        self.assertIn("simulated timeout", data["fallback_reason"])
        self.assertEqual(len(data["action_items"]), 1)
        self.assertEqual(data["action_items"][0].get("owner") or data["action_items"][0]["owner"], "Thabo")

    def test_service_uses_model_when_available(self):
        from organiser.service import OrganiserService
        from organiser.storage import Repository

        def ok_extract(text, today):
            return Extraction(summary="ok", action_items=[ActionItem(task="Do the thing", owner="Me")], engine="ollama")

        repo = Repository(self.db)
        service = OrganiserService(repo, Settings(db_path=self.db, provider="ollama"), extractor=ok_extract)
        result = service.add_note("some text")
        self.assertEqual(result["engine"], "ollama")
        self.assertIsNone(result["fallback_reason"])
        item = repo.list_items("open")[0]
        self.assertEqual(item["task"], "Do the thing")


if __name__ == "__main__":
    unittest.main()
