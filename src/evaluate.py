"""Scores the labelled set and prints the results table for the report.

    python src/evaluate.py                  # 60/40 tuning/holdout split
    python src/evaluate.py --split 1.0      # every row, for a quick look
    python src/evaluate.py --show-errors    # list each mistake with its flags

Only rows in data/seed_indian.csv are used. Nothing is invented here: if the
file has no rows, the script says so and prints nothing else.

A row is predicted "scam" when its score is 50 or more (the High band).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import os
import sys
from typing import Dict, List, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import score as scorer  # noqa: E402

CSV_PATH = os.path.join(ROOT, "data", "seed_indian.csv")
REPORT_PATH = os.path.join(ROOT, "eval", "holdout_report.md")
THRESHOLD = 50


def load_rows(path: str) -> List[Dict]:
    if not os.path.exists(path):
        return []
    rows = []
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            text = (row.get("text") or "").strip()
            label = (row.get("label") or "").strip().lower()
            if not text or label not in ("scam", "genuine"):
                continue
            rows.append({
                "id": (row.get("id") or "").strip(),
                "text": text.replace("\\n", "\n"),
                "label": label,
                "source": (row.get("source") or "").strip(),
                "why": (row.get("why") or "").strip(),
            })
    return rows


def is_holdout(row: Dict, tuning_fraction: float) -> bool:
    """Deterministic split: same row, same side, every run."""
    key = row["id"] or hashlib.md5(row["text"].encode()).hexdigest()
    bucket = int(hashlib.md5(key.encode()).hexdigest(), 16) % 1000
    return bucket >= int(tuning_fraction * 1000)


def metrics(rows: List[Tuple[str, int]]) -> Dict[str, float]:
    tp = sum(1 for label, s in rows if label == "scam" and s >= THRESHOLD)
    fn = sum(1 for label, s in rows if label == "scam" and s < THRESHOLD)
    fp = sum(1 for label, s in rows if label == "genuine" and s >= THRESHOLD)
    tn = sum(1 for label, s in rows if label == "genuine" and s < THRESHOLD)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    accuracy = (tp + tn) / len(rows) if rows else 0.0
    return {"tp": tp, "fp": fp, "tn": tn, "fn": fn, "precision": precision,
            "recall": recall, "f1": f1, "accuracy": accuracy, "n": len(rows)}


def show(title: str, m: Dict[str, float], errors: List[Dict]) -> None:
    print(f"\n=== {title} ({m['n']} rows, threshold {THRESHOLD}+) ===")
    if not m["n"]:
        print("no rows")
        return
    print(f"  true positives  (scam, flagged)      {m['tp']}")
    print(f"  false negatives (scam, missed)       {m['fn']}")
    print(f"  false positives (genuine, flagged)   {m['fp']}   <- the number to defend")
    print(f"  true negatives  (genuine, passed)    {m['tn']}")
    print(f"  precision {m['precision']:.2f}   recall {m['recall']:.2f}   "
          f"F1 {m['f1']:.2f}   accuracy {m['accuracy']:.2f}")
    if errors:
        print("\n  mistakes:")
        for e in errors:
            print(f"    [{e['label']:7s} -> {e['score']:3d}] {e['why'][:90] or e['id']}")
            print(f"        fired: {', '.join(e['flags']) or 'nothing'}")


def write_holdout_report(hold_metrics: Dict[str, float], hold_errors: List[Dict],
                         path: str = REPORT_PATH) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    genuine_n = hold_metrics["fp"] + hold_metrics["tn"]
    lines = [
        "# Holdout Evaluation Report",
        "",
        f"Threshold: `{THRESHOLD}+` (High / Very high).",
        "",
        "## Confusion matrix (holdout)",
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Holdout rows | {hold_metrics['n']} |",
        f"| True positives (scam flagged) | {hold_metrics['tp']} |",
        f"| False negatives (scam missed) | {hold_metrics['fn']} |",
        f"| False positives (genuine flagged) | {hold_metrics['fp']} of {genuine_n} |",
        f"| True negatives (genuine passed) | {hold_metrics['tn']} |",
        f"| Precision (fraud) | {hold_metrics['precision']:.2f} |",
        f"| Recall (fraud) | {hold_metrics['recall']:.2f} |",
        f"| F1 (fraud) | {hold_metrics['f1']:.2f} |",
        f"| Accuracy | {hold_metrics['accuracy']:.2f} |",
        "",
        "## Error analysis (up to 10 mistakes)",
        "",
    ]
    if not hold_errors:
        lines.append("No mistakes on the holdout split.")
    else:
        for e in hold_errors[:10]:
            lines.append(
                f"- `[{e['label']} -> {e['score']}]` `{e['id']}` — "
                f"{e['why'] or 'no reason recorded'} (fired: {', '.join(e['flags']) or 'none'})"
            )
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", type=float, default=0.6,
                    help="fraction of rows used for tuning; the rest is the holdout (default 0.6)")
    ap.add_argument("--csv", default=CSV_PATH)
    ap.add_argument("--show-errors", action="store_true")
    ap.add_argument("--write-report", action="store_true",
                    help="write holdout metrics and error analysis to eval/holdout_report.md")
    args = ap.parse_args()

    rows = load_rows(args.csv)
    if len(rows) < 4:
        print(f"Only {len(rows)} usable rows in {os.path.relpath(args.csv, ROOT)}.")
        print("Add rows with label 'scam' or 'genuine' before running this. "
              "The header is already there; see README.md for the labelling rules.")
        return 1

    scored = []
    for r in rows:
        res = scorer.score_text(r["text"])
        scored.append({**r, "score": res["score"], "band": res["band"],
                       "flags": [f["id"] for f in res["flags"]]})

    tune = [r for r in scored if not is_holdout(r, args.split)]
    hold = [r for r in scored if is_holdout(r, args.split)]
    if not tune or not hold:
        # With a small set the hash split can put everything on one side.
        # Fall back to an even split by id order so the script is still useful.
        ordered = sorted(scored, key=lambda r: r["id"])
        cut = max(1, int(len(ordered) * args.split))
        cut = min(cut, len(ordered) - 1)
        tune, hold = ordered[:cut], ordered[cut:]

    show("tuning rows (fix rules here)", metrics([(r["label"], r["score"]) for r in tune]),
         [r for r in tune if (r["label"] == "scam") != (r["score"] >= THRESHOLD)] if args.show_errors else [])
    show("holdout rows (report these)", metrics([(r["label"], r["score"]) for r in hold]),
         [r for r in hold if (r["label"] == "scam") != (r["score"] >= THRESHOLD)] if args.show_errors else [])
    show("all rows", metrics([(r["label"], r["score"]) for r in scored]), [])

    print("\nPaste these into the report's results section:")
    m = metrics([(r["label"], r["score"]) for r in hold])
    print(f"  held-out rows: {m['n']}  |  precision {m['precision']:.2f}  "
          f"recall {m['recall']:.2f}  F1 {m['f1']:.2f}")
    print(f"  false positives on genuine postings: {m['fp']} of "
          f"{m['fp'] + m['tn']} genuine rows")
    if args.write_report:
        hold_errors = [r for r in hold if (r["label"] == "scam") != (r["score"] >= THRESHOLD)]
        write_holdout_report(m, hold_errors)
        print(f"Wrote {os.path.relpath(REPORT_PATH, ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
