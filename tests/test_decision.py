"""Tests for the departure-board decision model (decision.py). No API calls.

Run:  python -m unittest discover -s tests -v
Rules / P1-P4 on fixed records: no MCP.  BoardOverMCP: starts the date_tool and
program_db servers once per student (about 2 s each), as the app does.
"""
import json
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import config  # noqa: E402
import decision  # noqa: E402

TODAY = date(2026, 12, 23)
PROGRAMS = {p["id"]: p for p in json.loads(config.PROGRAM_FILE.read_text(encoding="utf-8"))["programs"]}
P1 = dict(gpa=3.8, gpa_scale=4.3, ielts=7.5, ielts_low=7.0, budget=1_500_000, field="MS Computer Science", countries="UK")
P2 = dict(gpa=3.2, gpa_scale=4.3, ielts=6.0, ielts_low=5.5, budget=1_200_000, field="MS Data Science", countries="UK, Australia")
P3 = dict(gpa=3.5, gpa_scale=4.3, ielts=6.5, ielts_low=6.0, budget=600_000, field="MBA", countries="USA")
P4 = dict(gpa=3.0, gpa_scale=4.3, ielts=7.0, ielts_low=6.5, budget=1_000_000, field="MS Information Systems", countries="Any")

# What the board must show for each test student: id -> (tier, budget state, status)
EXPECTED = {
    "P1": {"UK-EDI-MSC-CS": ("Target", "over", "DELAYED")},
    "P2": {"AU-ADL-MDS": ("Target", "within", "DELAYED"),
           "UK-LEE-MSC-DSA": ("Target", "over", "DELAYED"),
           "uk-ds-1": ("Target", "over", "DELAYED"),
           "au-ds-1": ("Target", "over", "DELAYED"),
           "UK-MAN-MSC-DSAI-CS": ("Dream", "over", "DELAYED")},
    "P3": {"us-mba-1": ("Target", "over", "DELAYED"), "us-mba-2": ("Target", "over", "DELAYED")},
    "P4": {"AU-MEL-MIS": ("Target", "over", "DELAYED")},
}


def decide(pid, profile, today=TODAY, **changes):
    return decision.decide({**PROGRAMS[pid], **changes}, profile, [], today)


class Tiers(unittest.TestCase):
    def test_r1_safety_everything_stated_met_and_affordable(self):
        d = decide("AU-ADL-MDS", P1)
        self.assertEqual((d["tier"], d["rule"], d["status"], d["budget"]["state"]), ("Safety", "R1", "ON TIME", "within"))

    def test_r2_over_budget_alone_is_target_not_dream(self):
        d = decide("UK-EDI-MSC-CS", P1)  # P1 meets every academic requirement; tuition 30% over budget
        self.assertEqual((d["tier"], d["rule"]), ("Target", "R2"))
        self.assertEqual(d["budget"]["label"], "✗ 30% over")

    def test_budget_is_tuition_only(self):
        # Edinburgh's record has an official living-cost estimate (GBP 18,504); it must not count
        d = decide("UK-EDI-MSC-CS", P1)
        self.assertEqual(d["cost_twd"], 47_680 * config.FX_TO_TWD["GBP"])
        self.assertIsNotNone(d["living_twd"])

    def test_r2_unstated_ielts_band_caps_at_target(self):
        d = decide("AU-ADL-MDS", P1, ielts_min_band=None)
        self.assertEqual((d["tier"], d["rule"]), ("Target", "R2"))

    def test_r3_ielts_half_point_short_is_target(self):
        d = decide("AU-ADL-MDS", P2)  # 6.0 vs 6.5, band 5.5 vs 6.0
        self.assertEqual((d["tier"], d["rule"]), ("Target", "R3"))

    def test_r4_ielts_one_point_short_is_dream(self):
        d = decide("UK-MAN-MSC-DSAI-CS", P2)  # 6.0 vs 7.0
        self.assertEqual((d["tier"], d["rule"]), ("Dream", "R4"))

    def test_gpa_gap_is_in_percentage_points(self):
        # Adelaide asks 4.5/7 = 64.3%. 2.6/4.3 = 60.5% is 3.8 points below: closable.
        # 2.5/4.3 = 58.1% is 6.2 points below: not closable.
        near = dict(P1, gpa=2.6)
        far = dict(P1, gpa=2.5)
        self.assertEqual(decide("AU-ADL-MDS", near)["tier"], "Target")
        self.assertEqual(decide("AU-ADL-MDS", far)["tier"], "Dream")

    def test_gpa_compared_as_share_of_scale(self):
        # the model once said 3.2/4.3 is below Adelaide's 4.5/7; 74% is above 64%
        self.assertNotIn("GPA", [g["label"] for g in decide("AU-ADL-MDS", P2)["gaps"]])

    def test_scholarship_never_changes_tier_or_budget(self):
        rich = [dict(id="s", name="s", program_ids=["UK-EDI-MSC-CS"], min_gpa=0, gpa_scale=4.3,
                     amount=50_000, currency="GBP", deadline="2027-01-01")]
        p = PROGRAMS["UK-EDI-MSC-CS"]
        with_s, without = decision.decide(p, P1, rich, TODAY), decision.decide(p, P1, [], TODAY)
        self.assertEqual((with_s["tier"], with_s["budget"]), (without["tier"], without["budget"]))


class SameBasisAsFeasibility(unittest.TestCase):
    """The board and the Feasibility agent (which checks Ask the advisor) must agree on the budget."""

    def feasible_as_safety(self, pid, profile):
        p = PROGRAMS[pid]
        draft = {"programs": [{"id": pid, "tier": "Safety"}], "plan": []}
        problems, _ = decision.system2.feasibility(draft, {pid: p}, profile, [], TODAY)
        return not problems

    def test_every_program_every_student(self):
        for name, profile in (("P1", P1), ("P2", P2), ("P3", P3), ("P4", P4)):
            for pid in PROGRAMS:
                d = decide(pid, profile)
                with self.subTest(student=name, program=pid):
                    self.assertEqual(d["tier"] == "Safety", self.feasible_as_safety(pid, profile))


class DecisionPath(unittest.TestCase):
    """decision.path() explains the route; it must agree with decide() everywhere."""

    def test_p2_adelaide_example(self):
        self.assertEqual(decision.path(decide("AU-ADL-MDS", P2)),
                         "IELTS 6.0 < 6.5 (gap 0.5, closable) → band 5.5 < 6.0 (gap 0.5, closable) → GPA ✓ → Target (R3)")

    def test_ends_with_the_decision_for_every_pair(self):
        for name, profile in (("P1", P1), ("P2", P2), ("P3", P3), ("P4", P4)):
            for pid in PROGRAMS:
                d = decide(pid, profile)
                with self.subTest(student=name, program=pid):
                    self.assertTrue(decision.path(d).endswith(f"{d['tier']} ({d['rule']})"))
                    # the budget is part of the path only where it decides (no academic gap: R1 / R2)
                    self.assertEqual("tuition" in decision.path(d), d["rule"] in ("R1", "R2"))


class Status(unittest.TestCase):
    def test_on_time(self):
        self.assertEqual(decide("AU-ADL-MDS", P1)["status_detail"], "Meets every requirement")

    def test_delayed_says_by_how_much(self):
        d = decide("UK-LEE-MSC-DSA", P2)
        self.assertEqual(d["status"], "DELAYED")
        self.assertEqual(d["status_detail"], "IELTS 0.5 short · IELTS band 0.5 short · 18% over budget")

    def test_delayed_also_lists_what_is_not_stated(self):
        d = decide("au-ds-1", P2)  # Monash: no deadline published
        self.assertTrue(d["status_detail"].endswith("not stated: deadline"))

    def test_check_official_page_when_key_field_missing(self):
        d = decide("AU-ADL-MDS", P1, deadline=None, days_left=None)
        self.assertEqual((d["status"], d["status_detail"]), ("CHECK OFFICIAL PAGE", "Not stated: deadline"))

    def test_missing_gpa_alone_is_not_check(self):
        d = decide("AU-ADL-MDS", P1, gpa_min=None)
        self.assertEqual(d["status"], "ON TIME")

    def test_tuition_not_stated(self):
        d = decide("AU-ADL-MDS", P1, tuition_amount=None)
        self.assertEqual((d["budget"]["label"], d["status"], d["tier"]), ("? not stated", "CHECK OFFICIAL PAGE", "Target"))

    def test_closed_wins(self):
        d = decide("AU-ADL-MDS", P2, today=date(2027, 5, 1), days_left=None)
        self.assertEqual(d["status"], "CLOSED")

    def test_deadline_today_is_still_open(self):
        d = decide("AU-ADL-MDS", P1, today=date(2027, 4, 1), days_left=None)
        self.assertEqual((d["status"], d["days_left"]), ("ON TIME", 0))


class Order(unittest.TestCase):
    def test_tier_then_deadline_then_no_deadline_then_closed(self):
        recs = [dict(PROGRAMS["AU-ADL-MDS"], id="safe-late", deadline="2027-06-01", days_left=None),
                dict(PROGRAMS["AU-ADL-MDS"], id="safe-early", deadline="2027-02-01", days_left=None),
                dict(PROGRAMS["AU-ADL-MDS"], id="safe-none", deadline=None, days_left=None),
                dict(PROGRAMS["AU-ADL-MDS"], id="closed", deadline="2026-12-01", days_left=None),
                dict(PROGRAMS["AU-ADL-MDS"], id="target", ielts_min_band=7.5, deadline="2027-01-15", days_left=None)]
        ids = [d["id"] for d in decision.board(recs, P1, [], TODAY)]
        # Safety by deadline (no deadline last), then Target, then CLOSED at the very end
        self.assertEqual(ids, ["safe-early", "safe-late", "safe-none", "target", "closed"])

    def test_same_input_same_board(self):
        a = [d["id"] for d in decision.board(list(PROGRAMS.values()), P2, [], TODAY)]
        self.assertEqual(a, [d["id"] for d in decision.board(list(PROGRAMS.values()), P2, [], TODAY)])


class TestStudentsOnRecords(unittest.TestCase):
    """P1-P4 against the programs their search finds (no MCP)."""

    def test_expected(self):
        for name, profile in (("P1", P1), ("P2", P2), ("P3", P3), ("P4", P4)):
            for pid, want in EXPECTED[name].items():
                d = decide(pid, profile)
                with self.subTest(student=name, program=pid):
                    self.assertEqual((d["tier"], d["budget"]["state"], d["status"]), want)


class BoardOverMCP(unittest.TestCase):
    """The whole path the board uses: MCP search + Date tool + rules. No LLM."""

    def test_p1_to_p4(self):
        for name, profile in (("P1", P1), ("P2", P2), ("P3", P3), ("P4", P4)):
            result = decision.match(profile, scholarships=[])
            got = {d["id"]: (d["tier"], d["budget"]["state"], d["status"]) for d in result["rows"]}
            with self.subTest(student=name):
                self.assertTrue(result["matched"])
                self.assertEqual(got, EXPECTED[name])
                tools = {t.get("tool") for t in result["trace"]}
                self.assertTrue({"today", "search_programs"} <= tools)


if __name__ == "__main__":
    unittest.main()
