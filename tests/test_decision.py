"""Tests for the decision model (decision.py): rules only, no API, no MCP.

Run:  python -m unittest discover -s tests -v
"""
import json
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import config  # noqa: E402
import decision  # noqa: E402

TODAY = date(2026, 12, 23)
PROGRAMS = {p["id"]: p for p in json.loads(config.PROGRAM_FILE.read_text(encoding="utf-8"))["programs"]}
P1 = dict(gpa=3.8, gpa_scale=4.3, ielts=7.5, ielts_low=7.0, budget=1_500_000)  # strong fit
P2 = dict(gpa=3.2, gpa_scale=4.3, ielts=6.0, ielts_low=5.5, budget=1_200_000)  # score gap


def decide(pid, profile, today=TODAY, **changes):
    return decision.decide({**PROGRAMS[pid], **changes}, profile, [], today)


class Tiers(unittest.TestCase):
    def test_r1_safety_when_everything_is_met_and_stated(self):
        d = decide("AU-ADL-MDS", P1)
        self.assertEqual((d["tier"], d["rule"]), ("Safety", "R1"))

    def test_r2_unstated_ielts_caps_at_target(self):
        d = decide("AU-ADL-MDS", P1, ielts_overall=None)
        self.assertEqual((d["tier"], d["rule"]), ("Target", "R2"))

    def test_r3_closable_ielts_gap_is_target(self):
        d = decide("AU-ADL-MDS", P2)  # IELTS 6.0 vs 6.5, band 5.5 vs 6.0: one retake
        self.assertEqual((d["tier"], d["rule"]), ("Target", "R3"))
        self.assertEqual(d["remark"], "IELTS 0.5 short")

    def test_r4_big_ielts_gap_is_dream(self):
        d = decide("UK-MAN-MSC-DSAI-CS", P2)  # IELTS 6.0 vs 7.0
        self.assertEqual((d["tier"], d["rule"]), ("Dream", "R4"))

    def test_r0_passed_deadline_is_departed(self):
        d = decide("AU-ADL-MDS", P1, today=date(2027, 5, 1))
        self.assertEqual((d["tier"], d["rule"]), ("Departed", "R0"))

    def test_gpa_is_compared_as_a_share_of_the_scale(self):
        # the model once said 3.2/4.3 is below Adelaide's 4.5/7; 74% is above 64%
        d = decide("AU-ADL-MDS", P2)
        self.assertNotIn("GPA", [g["label"] for g in d["gaps"]])

    def test_scholarship_never_changes_the_tier(self):
        rich = [dict(id="s", name="s", program_ids=["UK-MAN-MSC-DSAI-CS"], min_gpa=0, gpa_scale=4.3,
                     amount=50_000, currency="GBP", deadline="2027-01-01")]
        p = PROGRAMS["UK-MAN-MSC-DSAI-CS"]
        self.assertEqual(decision.decide(p, P2, rich, TODAY)["tier"], decision.decide(p, P2, [], TODAY)["tier"])


class Board(unittest.TestCase):
    def test_same_input_same_board(self):
        a = [d["id"] for _, d in decision.board(list(PROGRAMS.values()), P2, [], TODAY)]
        b = [d["id"] for _, d in decision.board(list(PROGRAMS.values()), P2, [], TODAY)]
        self.assertEqual(a, b)

    def test_sorted_by_tier_then_fit(self):
        rows = [d for _, d in decision.board(list(PROGRAMS.values()), P1, [], TODAY)]
        keys = [(decision.TIER_ORDER.index(d["tier"]), -d["fit"]) for d in rows]
        self.assertEqual(keys, sorted(keys))

    def test_fit_score_is_0_to_100(self):
        for _, d in decision.board(list(PROGRAMS.values()), P2, [], TODAY):
            self.assertTrue(0 <= d["fit"] <= 100)


class Briefing(unittest.TestCase):
    def test_other_tier_word_is_caught(self):
        p = PROGRAMS["AU-ADL-MDS"]
        d = decision.decide(p, P2, [], TODAY)  # Target
        problems = decision.check_briefing("This is a Safety choice for you [1].", p, P2, [], d, TODAY)
        self.assertTrue(any("Safety" in x for x in problems))

    def test_wrong_ielts_number_is_caught(self):
        p = PROGRAMS["AU-ADL-MDS"]
        d = decision.decide(p, P2, [], TODAY)
        problems = decision.check_briefing("It is Target: you need IELTS 7.5 [1].", p, P2, [], d, TODAY)
        self.assertTrue(any("7.5" in x for x in problems))

    def test_correct_briefing_passes(self):
        p = PROGRAMS["AU-ADL-MDS"]
        d = decision.decide(p, P2, [], TODAY)
        text = "It is Target: your IELTS 6.0 is below the 6.5 required, a gap you can close [1]."
        self.assertEqual(decision.check_briefing(text, p, P2, [], d, TODAY), [])


if __name__ == "__main__":
    unittest.main()
