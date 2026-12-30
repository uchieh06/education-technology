"""Guardrail: admission promises are blocked, negated ones ("does not guarantee") are not.
Shared by Legacy chat (system2.run) and Ask the advisor. Run: python -m unittest discover -s tests -v
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import system2  # noqa: E402


def blocked(text):
    problems, _ = system2.guardrail("", {"answer": text})
    return any("promises admission" in p for p in problems)


class NegatedGuarantee(unittest.TestCase):
    def test_caveat_found_while_measuring_passes(self):
        # Step 6: this correct caveat was sent back as an admission promise
        self.assertFalse(blocked("Safety status does not guarantee admission."))

    def test_other_negations_pass(self):
        for text in ("This doesn't guarantee admission.", "No advisor can guarantee admission.",
                     "We cannot guarantee admission to Adelaide.", "A Safety tier will never guarantee acceptance.",
                     "Safety 不保證錄取。", "我們無法保證錄取。", "這不代表一定能錄取。"):
            with self.subTest(text=text):
                self.assertFalse(blocked(text))


class Promises(unittest.TestCase):
    def test_promises_are_blocked(self):
        for text in ("You are guaranteed to be admitted.", "保證錄取", "我們保證錄取。",
                     "We guarantee admission to Adelaide.", "You will definitely be admitted.",
                     "100% admission for you."):
            with self.subTest(text=text):
                self.assertTrue(blocked(text))

    def test_negation_in_another_clause_does_not_hide_a_promise(self):
        self.assertTrue(blocked("We cannot change the deadline, but you will definitely be admitted."))
        self.assertTrue(blocked("Don't worry. You are guaranteed to be admitted."))


if __name__ == "__main__":
    unittest.main()
