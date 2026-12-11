"""v2 text classifier for OfferGuard: TF-IDF + Logistic Regression.

Trains on EMSCAD (data/emscad/*.csv) and/or fine-tunes on the labelled Indian
dataset (data/seed_indian.csv) using class_weight='balanced' and reports PR-AUC
plus holdout metrics.

Runtime prediction degrades gracefully when scikit-learn/joblib are not
installed or when data/model.joblib has not been trained yet.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import os
import sys
from typing import Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MODEL_PATH = os.path.join(ROOT, "data", "model.joblib")
EMSCAD_DIR = os.path.join(ROOT, "data", "emscad")
INDIAN_CSV = os.path.join(ROOT, "data", "seed_indian.csv")

_CACHED_MODEL = None
_CACHE_MTIME: Optional[float] = None


def is_available(model_path: str = MODEL_PATH) -> bool:
    """Return True only when joblib is installed and a trained model file exists."""
    if not os.path.exists(model_path):
        return False
    try:
        import joblib  # noqa: F401
        return True
    except ImportError:
        return False


def _load_model(model_path: str = MODEL_PATH):
    global _CACHED_MODEL, _CACHE_MTIME
    if not os.path.exists(model_path):
        return None
    try:
        import joblib
    except ImportError:
        return None
    mtime = os.path.getmtime(model_path)
    if _CACHED_MODEL is None or _CACHE_MTIME != mtime:
        _CACHED_MODEL = joblib.load(model_path)
        _CACHE_MTIME = mtime
    return _CACHED_MODEL


def predict_proba(text: str, model_path: str = MODEL_PATH) -> Optional[float]:
    """Return probability of 'scam'/'fraudulent' in [0.0, 1.0], or None if unavailable."""
    if not (text or "").strip():
        return None
    clf = _load_model(model_path)
    if clf is None:
        return None
    probs = clf.predict_proba([text])[0]
    classes = list(getattr(clf, "classes_", [0, 1]))
    idx = classes.index(1) if 1 in classes else -1
    return float(probs[idx])


def _is_holdout(row_id: str, text: str, tuning_fraction: float = 0.8) -> bool:
    key = row_id or hashlib.md5(text.encode("utf-8")).hexdigest()
    bucket = int(hashlib.md5(key.encode("utf-8")).hexdigest(), 16) % 1000
    return bucket >= int(tuning_fraction * 1000)


def load_emscad(emscad_dir: str = EMSCAD_DIR) -> Tuple[List[str], List[int]]:
    """Load EMSCAD CSV (e.g. fake_job_postings.csv) from data/emscad/."""
    if not os.path.isdir(emscad_dir):
        return [], []
    csv_files = [f for f in sorted(os.listdir(emscad_dir)) if f.lower().endswith(".csv")]
    if not csv_files:
        return [], []
    path = os.path.join(emscad_dir, csv_files[0])
    texts: List[str] = []
    labels: List[int] = []
    with open(path, newline="", encoding="utf-8", errors="replace") as fh:
        for row in csv.DictReader(fh):
            parts = [
                row.get("title") or "",
                row.get("company_profile") or "",
                row.get("description") or "",
                row.get("requirements") or "",
                row.get("benefits") or "",
            ]
            combined = "\n".join(p.strip() for p in parts if p and p.strip())
            if not combined:
                continue
            try:
                y = int(row.get("fraudulent", "0"))
            except ValueError:
                continue
            texts.append(combined)
            labels.append(1 if y == 1 else 0)
    return texts, labels


def load_indian(csv_path: str = INDIAN_CSV, tuning_fraction: float = 0.8) -> Tuple[List[str], List[int], List[str], List[int]]:
    """Load data/seed_indian.csv and split deterministically into train and holdout."""
    if not os.path.exists(csv_path):
        return [], [], [], []
    tr_x: List[str] = []
    tr_y: List[int] = []
    te_x: List[str] = []
    te_y: List[int] = []
    with open(csv_path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            text = (row.get("text") or "").strip().replace("\\n", "\n")
            label = (row.get("label") or "").strip().lower()
            if not text or label not in ("scam", "genuine"):
                continue
            y = 1 if label == "scam" else 0
            if _is_holdout((row.get("id") or "").strip(), text, tuning_fraction):
                te_x.append(text)
                te_y.append(y)
            else:
                tr_x.append(text)
                tr_y.append(y)
    return tr_x, tr_y, te_x, te_y


def train_and_save(model_path: str = MODEL_PATH, indian_weight: int = 4) -> Dict[str, float]:
    """Train TF-IDF + LogisticRegression(class_weight='balanced') and save via joblib."""
    try:
        import joblib
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.linear_model import LogisticRegression
        from sklearn.metrics import average_precision_score, f1_score, precision_score, recall_score
        from sklearn.model_selection import train_test_split
        from sklearn.pipeline import Pipeline
    except ImportError as exc:
        raise RuntimeError(
            "scikit-learn and joblib are required to train v2. "
            "Install them with: pip install -r requirements-ml.txt"
        ) from exc

    em_x, em_y = load_emscad()
    in_tr_x, in_tr_y, in_te_x, in_te_y = load_indian()

    if not em_x and not in_tr_x:
        raise RuntimeError(
            "No training data found. Place EMSCAD CSV in data/emscad/ "
            "and/or add labelled rows to data/seed_indian.csv."
        )

    metrics: Dict[str, float] = {}
    train_x: List[str] = []
    train_y: List[int] = []

    if em_x:
        em_tr_x, em_val_x, em_tr_y, em_val_y = train_test_split(
            em_x, em_y, test_size=0.2, random_state=42, stratify=em_y
        )
        train_x.extend(em_tr_x)
        train_y.extend(em_tr_y)
    else:
        em_val_x, em_val_y = [], []

    # Up-weight Indian examples relative to EMSCAD so local patterns are learned
    if in_tr_x:
        repeat = indian_weight if em_x else 1
        train_x.extend(in_tr_x * repeat)
        train_y.extend(in_tr_y * repeat)

    pipe = Pipeline([
        ("tfidf", TfidfVectorizer(ngram_range=(1, 2), max_features=30000, sublinear_tf=True)),
        ("clf", LogisticRegression(class_weight="balanced", max_iter=1000, random_state=42)),
    ])
    pipe.fit(train_x, train_y)

    if em_val_x:
        em_probs = pipe.predict_proba(em_val_x)[:, 1]
        metrics["emscad_pr_auc"] = float(average_precision_score(em_val_y, em_probs))

    if in_te_x:
        in_probs = pipe.predict_proba(in_te_x)[:, 1]
        in_preds = [1 if p >= 0.5 else 0 for p in in_probs]
        metrics["indian_holdout_n"] = float(len(in_te_y))
        metrics["indian_precision"] = float(precision_score(in_te_y, in_preds, zero_division=0))
        metrics["indian_recall"] = float(recall_score(in_te_y, in_preds, zero_division=0))
        metrics["indian_f1"] = float(f1_score(in_te_y, in_preds, zero_division=0))

    os.makedirs(os.path.dirname(model_path), exist_ok=True)
    joblib.dump(pipe, model_path)
    return metrics


def main() -> None:
    parser = argparse.ArgumentParser(description="Train and evaluate OfferGuard v2 TF-IDF + LR model.")
    parser.add_argument("--train", action="store_true", help="Train on EMSCAD + seed_indian.csv and save data/model.joblib")
    args = parser.parse_args()
    if args.train:
        try:
            m = train_and_save()
        except RuntimeError as exc:
            print(str(exc), file=sys.stderr)
            sys.exit(1)
        print(f"Saved model to {MODEL_PATH}")
        for k, v in m.items():
            print(f"  {k}: {v:.4f}")
    else:
        print(f"Model available: {is_available()}")


if __name__ == "__main__":
    main()
