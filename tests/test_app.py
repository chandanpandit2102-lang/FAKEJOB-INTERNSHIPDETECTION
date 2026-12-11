"""Tests for the local web server endpoints and PDF text extraction.

    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import base64
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.request
import zlib
from http.server import ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import app  # noqa: E402
import evaluate  # noqa: E402
import model  # noqa: E402
import score  # noqa: E402


def _make_pdf(stream_bytes: bytes, compress: bool = False) -> bytes:
    body = zlib.compress(stream_bytes) if compress else stream_bytes
    return (
        b"%PDF-1.4\n"
        b"1 0 obj\n<< /Length " + str(len(body)).encode("ascii") + b" >>\n"
        b"stream\n" + body + b"\nendstream\nendobj\n%%EOF\n"
    )


class TestPdfExtraction(unittest.TestCase):
    def test_extracts_uncompressed_pdf_text(self):
        pdf = _make_pdf(b"BT (Pay Rs 1500 registration fee) Tj ET", compress=False)
        self.assertEqual(app.extract_pdf_text(pdf), "Pay Rs 1500 registration fee")

    def test_extracts_flatedecode_pdf_tj_array(self):
        pdf = _make_pdf(b"BT [(Offer ) -20 (Letter)] TJ ET", compress=True)
        self.assertEqual(app.extract_pdf_text(pdf), "Offer Letter")

    def test_non_pdf_returns_empty(self):
        self.assertEqual(app.extract_pdf_text(b"not a pdf"), "")


class TestServerEndpoints(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def _url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.port}{path}"

    def test_health_and_samples(self):
        with urllib.request.urlopen(self._url("/api/health")) as resp:
            self.assertEqual(resp.status, 200)
            self.assertTrue(json.loads(resp.read())["ok"])

        with urllib.request.urlopen(self._url("/api/samples")) as resp:
            samples = json.loads(resp.read())
            self.assertEqual(len(samples), 5)

    def test_score_endpoint(self):
        req = urllib.request.Request(
            self._url("/api/score"),
            data=json.dumps({"text": "Pay Rs 1000 fee via UPI hr@okicici", "checks": {"I4": True}}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req) as resp:
            data = json.loads(resp.read())
            self.assertGreaterEqual(data["score"], 75)
            self.assertEqual(data["band"], "Very high")

    def test_extract_pdf_endpoint(self):
        pdf = _make_pdf(b"BT (Share your OTP to confirm) Tj ET", compress=True)
        payload = {
            "kind": "pdf",
            "filename": "offer.pdf",
            "data_base64": "data:application/pdf;base64," + base64.b64encode(pdf).decode("ascii"),
        }
        req = urllib.request.Request(
            self._url("/api/extract"),
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req) as resp:
            data = json.loads(resp.read())
            self.assertTrue(data["ok"])
            self.assertIn("Share your OTP to confirm", data["text"])

    def test_history_endpoint(self):
        with urllib.request.urlopen(self._url("/api/history")) as resp:
            self.assertEqual(resp.status, 200)
            rows = json.loads(resp.read())
            self.assertIsInstance(rows, list)


class TestRoadmapFeatures(unittest.TestCase):
    def test_fusion_sixty_forty_and_decisive_floor(self):
        # 60% of 50 + 40% of 100 = 30 + 40 = 70
        self.assertEqual(score.fuse_score(50, 1.0, decisive=False), 70)
        # Decisive rule forces >= 75 even if model probability is 0.0
        self.assertEqual(score.fuse_score(75, 0.0, decisive=True), 75)
        r = score.score_text("Share your OTP to confirm", model_prob=0.1)
        self.assertGreaterEqual(r["score"], 75)
        self.assertEqual(r["fusion"], "60% rules + 40% model")

    def test_sqlite_logging_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "history.db")
            res = score.score_text("Pay Rs 1500 registration fee", use_model=False)
            app.log_check("Pay Rs 1500 registration fee", res, db_path=db)
            rows = app.recent_checks(limit=5, db_path=db)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["band"], "Very high")
            self.assertEqual(rows[0]["score"], res["score"])

    def test_write_holdout_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "holdout_report.md")
            m = {"n": 20, "tp": 9, "fn": 1, "fp": 1, "tn": 9,
                 "precision": 0.9, "recall": 0.9, "f1": 0.9, "accuracy": 0.9}
            errs = [{"id": "s001", "label": "scam", "score": 30, "why": "missed", "flags": ["C1"]}]
            evaluate.write_holdout_report(m, errs, path=out)
            with open(out, encoding="utf-8") as fh:
                content = fh.read()
            self.assertIn("Holdout Evaluation Report", content)
            self.assertIn("False positives (genuine flagged) | 1 of 10", content)

    def test_model_availability_graceful_without_artifact(self):
        self.assertFalse(model.is_available("/nonexistent/model.joblib"))
        self.assertIsNone(model.predict_proba("hello", model_path="/nonexistent/model.joblib"))


if __name__ == "__main__":
    unittest.main()
