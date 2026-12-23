import unittest
from datetime import date

from organiser.dates import parse_due


class DateParsingTests(unittest.TestCase):
    MON = date(2026, 12, 21)  # Monday

    def check(self, text, expected, anchor=None):
        due, phrase = parse_due(text, anchor or self.MON)
        self.assertEqual(due, expected, msg=f"{text!r} -> {due!r} ({phrase!r})")
        return phrase

    def test_relative_words(self):
        self.check("send it today", "2026-12-21")
        self.check("send it tonight", "2026-12-21")
        self.check("call tomorrow", "2026-12-22")
        self.check("do it by EOD", "2026-12-21")
        self.check("review in 3 days", "2026-12-24")
        self.check("deliver within 2 weeks", "2027-01-04")

    def test_weekdays_and_weeks(self):
        self.check("due Friday", "2026-12-25")
        self.check("this Friday", "2026-12-25")
        self.check("next Friday", "2027-01-01")
        self.check("by Thursday", "2026-12-24")
        self.check("end of week", "2026-12-25")
        self.check("next week", "2026-12-28")
        self.check("end of month", "2026-12-31")
        self.check("month end", "2026-12-31")
        self.check("next month", "2027-01-01")

    def test_explicit_dates(self):
        self.check("by 8 Jan", "2027-01-08")
        self.check("on 15 January", "2027-01-15")
        self.check("before 10 January 2027", "2027-01-10")
        self.check("due 30/12", "2026-12-30")
        self.check("due 15/01/2027", "2027-01-15")
        self.check("on 2027-02-01", "2027-02-01")
        self.check("January 15, 2027", "2027-01-15")

    def test_same_day_and_weekend(self):
        self.check("today please", "2026-12-21")
        self.check("this weekend", "2026-12-26")
        self.check("by Friday", "2026-12-25")

    def test_saturday_next_friday_is_following_week(self):
        sat = date(2026, 12, 26)
        self.check("next Friday", "2027-01-01", anchor=sat)
        self.check("this Friday", "2027-01-01", anchor=sat)
        self.check("tomorrow", "2026-12-27", anchor=sat)

    def test_no_date_returns_none(self):
        self.assertEqual(parse_due("follow up with the vendor ASAP", self.MON), (None, None))
        self.assertEqual(parse_due("", self.MON), (None, None))

    def test_returns_original_phrase(self):
        phrase = self.check("Lerato to update the guide, due tomorrow", "2026-12-22")
        self.assertEqual(phrase.lower(), "tomorrow")

    def test_year_rolls_forward(self):
        self.check("submit by 5 December", "2027-12-05")

    def test_invalid_numeric_is_ignored(self):
        self.assertEqual(parse_due("version 1.30 is out", self.MON), (None, None))


if __name__ == "__main__":
    unittest.main()
