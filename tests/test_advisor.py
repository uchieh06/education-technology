"""Tests for "Ask the advisor" (advisor.py). No API calls: a fake model stands in.

Run:  python -m unittest discover -s tests -v
"""
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import advisor  # noqa: E402
import config  # noqa: E402
import decision  # noqa: E402

TODAY = date(2026, 12, 23)
PROGRAMS = {p["id"]: p for p in json.loads(config.PROGRAM_FILE.read_text(encoding="utf-8"))["programs"]}
ADELAIDE = PROGRAMS["AU-ADL-MDS"]
P2 = dict(gpa=3.2, gpa_scale=4.3, ielts=6.0, ielts_low=5.5, budget=1_200_000, field="MS Data Science",
          countries="UK, Australia")
D = decision.decide(ADELAIDE, P2, [], TODAY)  # Target: GPA ✓, IELTS ✗, band ✗, budget ✓

# The 12/11 real-model mistake (docs/test_results_real.md): 3.2/4.3 = 74.4% is ABOVE 4.5/7 = 64.3%
WRONG_1211 = "Your GPA of 3.2/4.3 is below Adelaide's stated 4.5/7 requirement [1]."
GOOD = ("Adelaide is a Target for you: your GPA of 3.2/4.3 meets the 4.5/7 requirement, but your IELTS "
        "overall 6.0 is below the 6.5 required and your lowest band 5.5 is below 6.0 [1]. "
        "Retake IELTS and aim for 6.5 overall with no band under 6.0.")


class FeasibilityClaims(unittest.TestCase):
    def test_reproduces_and_blocks_the_1211_gpa_error(self):
        problems = advisor.feasibility(WRONG_1211, D)
        self.assertEqual(len(problems), 1)
        self.assertIn("GPA requirement is not met", problems[0])
        self.assertIn("✓", problems[0])

    def test_same_error_in_chinese(self):
        self.assertTrue(advisor.feasibility("你的 GPA 3.2/4.3 低於 Adelaide 要求的 4.5/7 [1]。", D))

    def test_correct_advice_passes(self):
        self.assertEqual(advisor.feasibility(GOOD, D), [])

    def test_ielts_said_to_be_met_is_blocked(self):
        self.assertTrue(advisor.feasibility("Your IELTS meets the requirement [1].", D))

    def test_lowest_band_said_to_be_met_is_blocked(self):
        self.assertTrue(advisor.feasibility("Your lowest band is above the minimum [1].", D))

    def test_budget_said_to_be_over_is_blocked(self):
        self.assertTrue(advisor.feasibility("The tuition is over your budget [1].", D))  # board: ✓ within

    def test_advice_about_the_future_is_not_a_claim(self):
        self.assertEqual(advisor.feasibility("Aim to exceed 6.5 overall and reach 6.0 in every band.", D), [])

    def test_decimal_points_do_not_split_the_sentence(self):
        self.assertTrue(advisor.feasibility("Your GPA of 3.2 is below the 4.5 needed [1].", D))

    def test_other_tier_is_blocked(self):
        self.assertTrue(advisor.feasibility("Adelaide is a Safety choice [1].", D))

    def test_unstated_requirement_cannot_be_claimed(self):
        d = decision.decide(ADELAIDE, P2, [], TODAY)
        d = {**d, "checks": [dict(c, result="not stated") if c["label"] == "GPA" else c for c in d["checks"]]}
        self.assertTrue(advisor.feasibility("Your GPA meets the requirement [1].", d))


class Pipeline(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(advisor, "CACHE_FILE", Path(self.tmp.name) / "advice_cache.json")
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    @staticmethod
    def fake(replies):
        calls = []

        def llm(mode, system, messages, mock_fn):
            calls.append(mode)
            return replies[len(calls) - 1], {"input_tokens": 1000, "output_tokens": 100}
        return llm, calls

    def ask(self, llm, **kw):
        args = dict(provider="Fake", model="fake-1", language="English") | kw
        return advisor.ask(llm, ADELAIDE, P2, [], D, TODAY, args["provider"], args["model"], args["language"])

    def test_wrong_draft_goes_back_then_passes_then_cached(self):
        llm, calls = self.fake([WRONG_1211, GOOD])
        r = self.ask(llm)
        self.assertEqual(calls, ["Advisor draft", "Advisor revision 1"])
        self.assertEqual(r["verification"]["Feasibility"]["status"], "revised")
        self.assertEqual((r["llm_calls"], r["tokens"], r["cached"], r["saved"]), (2, {"input": 2000, "output": 200}, False, True))
        llm2, calls2 = self.fake([])
        r2 = self.ask(llm2)
        self.assertEqual((calls2, r2["cached"], r2["llm_calls"], r2["text"]), ([], True, 0, GOOD))
        self.assertEqual(r2["first"]["llm_calls"], 2)

    def test_at_most_two_revisions_and_failed_advice_is_not_cached(self):
        llm, calls = self.fake([WRONG_1211] * 3)
        r = self.ask(llm)
        self.assertEqual(len(calls), 3)  # draft + 2 revisions
        self.assertEqual(r["verification"]["Feasibility"]["status"], "failed")
        self.assertFalse(r["saved"])
        llm2, calls2 = self.fake([GOOD])
        self.assertFalse(self.ask(llm2)["cached"])  # asked again, not served from cache
        self.assertEqual(len(calls2), 1)

    def test_key_changes_with_model_language_verification_rules(self):
        base = advisor.cache_key(P2, ADELAIDE, "ATP", "gpt-5.6-luna", "English")
        self.assertNotEqual(base, advisor.cache_key(P2, ADELAIDE, "ATP", "other-model", "English"))
        self.assertNotEqual(base, advisor.cache_key(P2, ADELAIDE, "ATP", "gpt-5.6-luna", "Traditional Chinese"))
        self.assertNotEqual(base, advisor.cache_key(P2, dict(ADELAIDE, last_verified="2027-01-05"), "ATP", "gpt-5.6-luna", "English"))
        self.assertNotEqual(base, advisor.cache_key(dict(P2, ielts=6.5), ADELAIDE, "ATP", "gpt-5.6-luna", "English"))
        with mock.patch.object(config, "RULES_VERSION", config.RULES_VERSION + 1):
            self.assertNotEqual(base, advisor.cache_key(P2, ADELAIDE, "ATP", "gpt-5.6-luna", "English"))
        with mock.patch.object(config, "FX_AS_OF", "new table"):
            self.assertNotEqual(base, advisor.cache_key(P2, ADELAIDE, "ATP", "gpt-5.6-luna", "English"))

    def test_wrong_number_is_caught_by_fact_check(self):
        llm, _ = self.fake(["Adelaide asks for IELTS 7.5 overall [1]."] * 3)
        r = self.ask(llm)
        self.assertEqual(r["verification"]["Fact-check"]["status"], "failed")

    def test_admission_promise_is_caught_by_guardrail(self):
        llm, _ = self.fake(["We guarantee admission to Adelaide [1]."] * 3)
        self.assertEqual(self.ask(llm)["verification"]["Guardrail"]["status"], "failed")


if __name__ == "__main__":
    unittest.main()
