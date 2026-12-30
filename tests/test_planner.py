"""Tests for My plan (planner.py): rules only, no API, no MCP.

Run:  python -m unittest discover -s tests -v
"""
import json
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import config  # noqa: E402
import decision  # noqa: E402
import planner  # noqa: E402

TODAY = date(2026, 12, 23)
PROGRAMS = {p["id"]: p for p in json.loads(config.PROGRAM_FILE.read_text(encoding="utf-8"))["programs"]}
P1 = dict(gpa=3.8, gpa_scale=4.3, ielts=7.5, ielts_low=7.0, budget=1_500_000)
P2 = dict(gpa=3.2, gpa_scale=4.3, ielts=6.0, ielts_low=5.5, budget=1_200_000)


def plan(ids, profile, today=TODAY, programs=PROGRAMS):
    rows = [decision.decide(programs[i], profile, [], today) for i in ids]
    return planner.build(rows, programs, today)


class Steps(unittest.TestCase):
    def test_p2_adelaide_counted_back_from_1_april(self):
        steps = plan(["AU-ADL-MDS"], P2)["steps"]
        self.assertEqual([(s["date"], s["weeks_before"]) for s in steps], [
            ("2026-12-23", None), ("2027-02-04", 8), ("2027-02-18", 6), ("2027-03-04", 4), ("2027-03-18", 2),
            ("2027-03-25", 1), ("2027-04-01", 0)])
        self.assertEqual(steps[0]["task"], "Start IELTS preparation: aim for 6.5 overall, no band below 6.0")
        self.assertTrue(steps[1]["task"].startswith("Take IELTS again: 6.5 overall, no band below 6.0"))
        self.assertEqual(steps[-1]["kind"], "deadline")

    def test_no_ielts_step_without_an_ielts_gap(self):
        tasks = [s["task"] for s in plan(["AU-ADL-MDS"], P1)["steps"]]
        self.assertFalse(any("IELTS" in t for t in tasks))

    def test_every_step_between_today_and_its_deadline(self):
        ids = ["AU-ADL-MDS", "UK-MAN-MSC-DSAI-CS", "UK-LEE-MSC-DSA", "UK-EDI-MSC-CS"]
        for s in plan(ids, P2)["steps"]:
            deadline = PROGRAMS[s["program_id"]]["deadline"]
            with self.subTest(step=s["task"]):
                self.assertGreaterEqual(s["date"], TODAY.isoformat())
                self.assertLessEqual(s["date"], deadline)

    def test_step_before_today_moves_to_today_and_is_late(self):
        today = date(2027, 3, 10)  # Adelaide deadline 2027-04-01: the 8, 6 and 4 week steps are past
        steps = plan(["AU-ADL-MDS"], P2, today=today)["steps"]
        late = [s for s in steps if s["late"]]
        self.assertEqual([s["weeks_before"] for s in late], [8, 6, 4])  # starting IELTS prep today is not late
        self.assertTrue(all(s["date"] == "2027-03-10" for s in late))
        self.assertEqual(late[0]["due"], "2027-02-04")

    def test_one_ielts_step_for_several_programs(self):
        steps = plan(["UK-LEE-MSC-DSA", "UK-MAN-MSC-DSAI-CS", "AU-ADL-MDS"], P2)["steps"]
        prep = [s for s in steps if s["task"].startswith("Start IELTS")]
        test = [s for s in steps if s["task"].startswith("Take IELTS")]
        self.assertEqual((len(prep), len(test)), (1, 1))
        self.assertEqual(prep[0]["date"], "2026-12-23")
        # earliest: Manchester 2027-03-01 - 8 weeks; highest: Manchester 7.0 overall, 6.5 band
        self.assertEqual(test[0]["date"], "2027-01-04")
        self.assertIn("7.0 overall, no band below 6.5", test[0]["task"])
        self.assertIn("7.0 overall, no band below 6.5", prep[0]["task"])

    def test_sorted_by_date_across_programs(self):
        dates = [s["date"] for s in plan(["UK-LEE-MSC-DSA", "AU-ADL-MDS"], P2)["steps"]]
        self.assertEqual(dates, sorted(dates))

    def test_no_deadline_gives_a_note_not_steps(self):
        p = plan(["au-ds-1"], P2)  # Monash: no deadline published
        self.assertEqual(p["steps"], [])
        self.assertIn("no deadline is published", p["notes"][0])

    def test_closed_program_is_skipped(self):
        p = plan(["AU-ADL-MDS"], P2, today=date(2027, 5, 1))
        self.assertEqual(p["steps"], [])
        self.assertIn("has passed", p["notes"][0])

    def test_rules_come_from_config(self):
        rules = [{"weeks_before": 3, "when": "always", "task": "Only step for {school}"}]
        with mock.patch.object(config, "PLAN_RULES", rules):
            steps = plan(["AU-ADL-MDS"], P2)["steps"]
        self.assertEqual([(s["date"], s["task"]) for s in steps],
                         [("2027-03-11", "Only step for Adelaide University"),
                          ("2027-04-01", "Deadline: Adelaide University · Master of Data Science")])

    def test_calendar_file_has_every_step(self):
        p = plan(["AU-ADL-MDS"], P2)
        self.assertEqual(planner.ics(p).count("BEGIN:VEVENT"), len(p["steps"]))


if __name__ == "__main__":
    unittest.main()
