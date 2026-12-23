import unittest
from datetime import date
from pathlib import Path

from organiser.heuristics import extract
from organiser.models import ActionItem, Extraction, clean_owner, clean_priority, normalise_key

SAMPLES = Path(__file__).resolve().parent.parent / "samples"


def sample(name):
    return (SAMPLES / name).read_text(encoding="utf-8")


def by_text(items, needle):
    matches = [item for item in items if needle.lower() in item.task.lower()]
    if not matches:
        raise AssertionError(f"no item containing {needle!r} in {[i.task for i in items]}")
    return matches[0]


class HeuristicExtractionTests(unittest.TestCase):
    def test_standup_notes(self):
        ex = extract(sample("notes_1_standup.txt"), date(2026, 12, 21))
        self.assertEqual(len(ex.action_items), 6)
        quote = by_text(ex.action_items, "revised quote")
        self.assertEqual(quote.owner, "Thabo")
        self.assertEqual(quote.due_date, "2026-12-25")
        self.assertEqual(quote.due_text, "Friday")
        self.assertNotIn("Friday", quote.task)

        guide = by_text(ex.action_items, "onboarding guide")
        self.assertEqual(guide.owner, "Lerato")
        self.assertEqual(guide.due_date, "2026-12-22")
        self.assertEqual(guide.priority, "high")

        ssl = by_text(ex.action_items, "SSL")
        self.assertEqual(ssl.owner, "Sipho")
        self.assertIsNone(ssl.due_date)
        self.assertEqual(ssl.due_text, "ASAP")
        self.assertEqual(ssl.priority, "high")

        demo = by_text(ex.action_items, "demo environment")
        self.assertEqual(demo.owner, "Me")
        self.assertEqual(demo.due_date, "2027-01-08")

        room = by_text(ex.action_items, "boardroom")
        self.assertEqual(room.owner, "Me")
        self.assertEqual(room.due_date, "2026-12-24")

        photos = by_text(ex.action_items, "team photos")
        self.assertEqual(photos.priority, "low")
        self.assertEqual(photos.owner, "Unassigned")

        self.assertEqual(len(ex.decisions), 1)
        self.assertIn("cheaper hosting tier", ex.decisions[0])
        self.assertEqual(len(ex.open_questions), 1)
        self.assertIn("staging domain", ex.open_questions[0])
        self.assertIn("6 action items", ex.summary)

    def test_voice_transcript(self):
        ex = extract(sample("notes_2_voice_note.txt"), date(2026, 12, 21))
        self.assertEqual(len(ex.action_items), 6)
        pricing = by_text(ex.action_items, "pricing numbers")
        self.assertEqual(pricing.owner, "Speaker 2")
        self.assertEqual(pricing.due_date, "2026-12-21")
        self.assertEqual(pricing.priority, "high")
        cover = by_text(ex.action_items, "cover page")
        self.assertEqual(cover.owner, "Speaker 2")
        self.assertEqual(cover.task, "Draft the cover page")

        naledi = by_text(ex.action_items, "Naledi to confirm")
        self.assertEqual(naledi.owner, "Unassigned")
        self.assertEqual(naledi.due_date, "2026-12-25")

        nda = by_text(ex.action_items, "NDA")
        self.assertEqual(nda.owner, "Unassigned")
        self.assertEqual(nda.task, "Send me the signed NDA")

        venue = by_text(ex.action_items, "venue booking")
        self.assertEqual(venue.owner, "Bongi")
        self.assertEqual(venue.due_date, "2026-12-22")

        claim = by_text(ex.action_items, "travel claim")
        self.assertEqual(claim.owner, "Speaker 1")
        self.assertEqual(claim.due_date, "2026-12-30")

        self.assertEqual(len(ex.decisions), 1)
        self.assertIn("two phases", ex.decisions[0])
        self.assertEqual(ex.open_questions, [])

    def test_whatsapp_dump(self):
        ex = extract(sample("notes_3_whatsapp_dump.txt"), date(2026, 12, 22))
        self.assertEqual(len(ex.action_items), 5)
        scanners = by_text(ex.action_items, "scanners")
        self.assertEqual(scanners.owner, "Ayesha")
        self.assertEqual(scanners.due_date, "2026-12-22")
        self.assertEqual(scanners.priority, "high")

        stock = by_text(ex.action_items, "stock list")
        self.assertEqual(stock.owner, "Ayesha")
        self.assertEqual(stock.due_date, "2026-12-31")

        route = by_text(ex.action_items, "route with dispatch")
        self.assertEqual(route.owner, "Musa")
        self.assertEqual(route.due_text, "ASAP")
        self.assertEqual(route.priority, "high")

        licence = by_text(ex.action_items, "vehicle licence")
        self.assertEqual(licence.owner, "Musa")
        self.assertEqual(licence.due_date, "2027-01-10")

        done = by_text(ex.action_items, "Do it")
        self.assertEqual(done.owner, "Sipho")
        self.assertEqual(done.due_date, "2026-12-22")
        self.assertEqual(done.priority, "high")

        self.assertEqual(len(ex.decisions), 1)
        self.assertIn("new courier", ex.decisions[0])
        self.assertEqual(len(ex.open_questions), 1)
        self.assertIn("supplier contacts", ex.open_questions[0])

    def test_no_false_positives_on_plain_text(self):
        text = (
            "Hi team. The office is closed on Friday. We had a good quarter and the client is happy. "
            "Thanks everyone for the hard work. See you at the year end function."
        )
        ex = extract(text, date(2026, 12, 21))
        self.assertEqual(ex.action_items, [])
        self.assertEqual(ex.decisions, [])
        self.assertEqual(ex.open_questions, [])

    def test_never_invents_owner_or_date(self):
        ex = extract("Please review the draft.", date(2026, 12, 21))
        self.assertEqual(len(ex.action_items), 1)
        item = ex.action_items[0]
        self.assertEqual(item.owner, "Unassigned")
        self.assertIsNone(item.due_date)
        self.assertIsNone(item.due_text)
        self.assertEqual(item.priority, "medium")

    def test_duplicate_items_in_same_note_are_collapsed(self):
        text = "Thabo will send the report by Friday.\nThabo will send the report by Friday."
        ex = extract(text, date(2026, 12, 21))
        self.assertEqual(len(ex.action_items), 1)

    def test_item_cap(self):
        text = "\n".join(f"Thabo will send report number {i} by Friday." for i in range(45))
        ex = extract(text, date(2026, 12, 21))
        self.assertEqual(len(ex.action_items), 30)


class ModelHelperTests(unittest.TestCase):
    def test_clean_owner(self):
        self.assertEqual(clean_owner("i"), "Me")
        self.assertEqual(clean_owner(None), "Unassigned")
        self.assertEqual(clean_owner("tbd"), "Unassigned")
        self.assertEqual(clean_owner("  thabo   mokoena "), "Thabo Mokoena")

    def test_clean_priority(self):
        self.assertEqual(clean_priority("HIGH"), "high")
        self.assertEqual(clean_priority("urgent"), "medium")
        self.assertEqual(clean_priority(None), "medium")

    def test_normalise_key(self):
        a = normalise_key("Send the report!", "Thabo", "2026-12-25")
        b = normalise_key("send the report", "thabo", "2026-12-25")
        c = normalise_key("send the report", "thabo", None)
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)


if __name__ == "__main__":
    unittest.main()
