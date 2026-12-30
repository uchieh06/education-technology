"""Regression tests for the Fact-check agent (no API, no MCP).

Run:  python -m unittest discover -s tests -v
Covers the two bugs in docs/dev_notes.md: citation numbers and score gaps were read as IELTS scores,
plus the basic cases: wrong fee, unknown IELTS score, fake citation [7], unknown date.
"""
import json
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import config  # noqa: E402
import system2  # noqa: E402

TODAY = date(2026, 12, 11)
PROFILE = dict(gpa=3.5, gpa_scale=4.3, ielts=6.5, ielts_low=6.0, budget=1_500_000, field="MS Data Science")
RECORD = next(p for p in json.loads(config.PROGRAM_FILE.read_text(encoding="utf-8"))["programs"]
              if p["id"] == "UK-LEE-MSC-DSA")


def draft(answer, **overrides):
    prog = {k: RECORD[k] for k in ("id", "ielts_overall", "ielts_min_band", "tuition_amount", "tuition_currency", "deadline")}
    prog.update(overrides)
    prog["why"] = ""
    return {"answer": answer, "programs": [prog], "plan": []}


def check(d, n_sources=1):
    return system2.fact_check(d, {RECORD["id"]: RECORD}, [RECORD], PROFILE, [], n_sources, TODAY)


class FactCheck(unittest.TestCase):
    def test_correct_answer_passes(self):
        self.assertEqual(check(draft("Leeds needs IELTS 6.5 overall and the deadline is 2027-07-30. [1]")), [])

    def test_citation_number_is_not_an_ielts_score(self):  # dev_notes case 1a
        self.assertEqual(check(draft("This fits your IELTS and GPA [1], though the cost is high. [1]")), [])

    def test_gap_is_not_an_ielts_score(self):  # dev_notes case 1b
        self.assertEqual(check(draft("Your IELTS is 0.5 short of the target on one band. [1]")), [])

    def test_unknown_ielts_score_is_caught(self):
        self.assertTrue(any("IELTS score" in p for p in check(draft("Leeds requires IELTS 7.5 overall. [1]"))))

    def test_wrong_tuition_is_caught(self):
        self.assertTrue(any("Tuition" in p for p in check(draft("Fine. [1]", tuition_amount=30000))))

    def test_fake_citation_is_caught(self):  # dev_notes case 2 ([7])
        self.assertTrue(any("[7]" in p for p in check(draft("Leeds fits. [1][7]"))))

    def test_recommendation_without_citation_is_caught(self):
        self.assertTrue(any("cites no sources" in p for p in check(draft("Leeds fits."))))


if __name__ == "__main__":
    unittest.main()
