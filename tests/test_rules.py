"""Tests for the rule library and the scorer.

    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import extract  # noqa: E402
import rules  # noqa: E402
import score  # noqa: E402

SCAM_FEE = """Congratulations, your CV has been selected for a data analyst internship.
No interview is required. To confirm your seat, a refundable registration fee of
Rs 1,588 is required. Payment on UPI: hr.team@okhdfcbank. Limited seats, offer expires today.
Contact us on WhatsApp wa.me/919000000000."""

OTP_ONLY = """Hello, we are verifying your account before onboarding. Please share the OTP
you received on your phone to confirm your joining date."""

CLEAN = """Graduate Engineer Trainee, Bengaluru (Hybrid). You will report to the Engineering
Manager and work with the embedded systems team three days a week in our Bengaluru office.
B.E. in EEE or ECE. Stipend Rs 25,000 per month. Apply on our careers page at
https://nimbusanalytics.example/careers."""

NEGATED = """We never ask for a fee, and we never ask for an OTP at any stage of the process.
The role is in Bengaluru and you will report to the Engineering Manager."""

BORDERLINE = """Hi, I am Rohit from Brightpath Staffing. Data entry executive, work from home,
20 hours a week, Rs 18,000 a month. Send your resume to brightpathstaffing@gmail.com and we
will call you on 9876543210 for a short interview this week. No fee is charged at any stage.
The work is simple data entry from your own laptop and training will be given on the first day."""


class TestLibrary(unittest.TestCase):
    def test_twenty_nine_rules_in_seven_groups(self):
        rules.validate()
        self.assertEqual(len(rules.RULES), 29)
        self.assertEqual(len(rules.GROUPS), 7)

    def test_points_are_positive_and_ids_unique(self):
        self.assertEqual(len({r.id for r in rules.RULES}), 29)
        for r in rules.RULES:
            self.assertGreater(r.points, 0, r.id)

    def test_never_accuses(self):
        for r in rules.RULES:
            lowered = (r.label + " " + r.why).lower()
            self.assertNotIn("fraud", lowered)
            self.assertNotIn("is fake", lowered)

    def test_two_manual_rules(self):
        manual = [r.id for r in rules.RULES if r.kind == "manual"]
        self.assertEqual(sorted(manual), ["I4", "I5"])


class TestScoring(unittest.TestCase):
    def test_money_forces_very_high(self):
        r = score.score_text(SCAM_FEE)
        self.assertGreaterEqual(r["score"], 75)
        self.assertEqual(r["band"], "Very high")
        self.assertTrue(r["decisive"])

    def test_otp_alone_forces_very_high(self):
        r = score.score_text(OTP_ONLY)
        self.assertGreaterEqual(r["score"], 75)
        self.assertTrue(r["decisive"])

    def test_clean_posting_stays_low(self):
        r = score.score_text(CLEAN)
        self.assertLess(r["score"], 25)
        self.assertEqual(r["band"], "Low")

    def test_negation_suppresses_a_flag(self):
        r = score.score_text(NEGATED)
        ids = [f["id"] for f in r["flags"]]
        self.assertNotIn("D2", ids)
        self.assertTrue(any(s["id"] == "D2" for s in r["suppressed"]))

    def test_borderline_lands_in_caution(self):
        r = score.score_text(BORDERLINE)
        self.assertGreaterEqual(r["score"], 25)
        self.assertLess(r["score"], 50)
        self.assertEqual(r["band"], "Caution")

    def test_score_caps_at_one_hundred(self):
        r = score.score_text(SCAM_FEE * 2)
        self.assertEqual(r["score"], 100)
        self.assertTrue(r["capped"])

    def test_empty_text(self):
        r = score.score_text("")
        self.assertEqual(r["score"], 0)
        self.assertEqual(r["flags"], [])

    def test_bands(self):
        self.assertEqual(score.band_for(0), "Low")
        self.assertEqual(score.band_for(24), "Low")
        self.assertEqual(score.band_for(25), "Caution")
        self.assertEqual(score.band_for(49), "Caution")
        self.assertEqual(score.band_for(50), "High")
        self.assertEqual(score.band_for(74), "High")
        self.assertEqual(score.band_for(75), "Very high")
        self.assertEqual(score.band_for(100), "Very high")

    def test_manual_rule_scores_only_when_ticked(self):
        base = score.score_text(BORDERLINE)["score"]
        ticked = score.score_text(BORDERLINE, {"I4": True})["score"]
        self.assertEqual(ticked, min(100, base + rules.BY_ID["I4"].points))

    def test_evidence_is_quoted_from_the_input(self):
        r = score.score_text(SCAM_FEE)
        for f in r["flags"]:
            if f.get("manual"):
                continue
            self.assertTrue(f["evidence"].strip(), f["id"])

    def test_every_group_can_fire(self):
        cases = {
            "Money": "Please pay a registration fee of Rs 1,500 to confirm your seat.",
            "Process": "This is a direct selection, no interview is required.",
            "Identity": "Write to me at hr.recruiter@gmail.com with your CV.",
            "Terms": "Work 1 hour a day, no experience needed.",
            "Pressure": "Only 2 seats left, apply within 6 hours.",
            "Channel": "Join our Telegram group: t.me/quickearn_tasks",
            "Data": "Please share the OTP you received to verify your account.",
        }
        for group, text in cases.items():
            r = score.score_text(text)
            groups = {f["group"] for f in r["flags"]}
            self.assertIn(group, groups, f"{group} never fired for: {text}")

    def test_no_flag_without_a_rule(self):
        r = score.score_text(CLEAN)
        self.assertEqual(r["flags"], [])


class TestGstin(unittest.TestCase):
    """The GSTIN checksum is computed here, offline. It is not a registry lookup."""

    def test_known_valid_numbers_pass(self):
        for g in ("27AAPFU0939F1ZV", "29AAGCB7383J1Z4"):
            self.assertTrue(extract.gstin_checksum_ok(g), g)

    def test_invented_number_fails(self):
        self.assertFalse(extract.gstin_checksum_ok("27AAACZ9999K1Z5"))

    def test_status_words(self):
        self.assertEqual(extract.gstin_status(""), "empty")
        self.assertEqual(extract.gstin_status("27AAACZ9999K"), "bad_format")
        self.assertEqual(extract.gstin_status("27AAACZ9999K1Z5"), "bad_checksum")
        self.assertEqual(extract.gstin_status("27AAPFU0939F1ZV"), "checksum_ok")

    def test_gstin_from_text_reaches_the_verification_block(self):
        r = score.score_text("Send your details. GSTIN 27AAACZ9999K1Z5 is on our letterhead.")
        self.assertEqual(r["verification"]["gstin"], "27AAACZ9999K1Z5")
        self.assertEqual(r["verification"]["gstin_status"], "bad_checksum")


if __name__ == "__main__":
    unittest.main(verbosity=2)
