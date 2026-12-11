# Holdout Evaluation Report

No evaluation rows have been scored yet because `data/seed_indian.csv` currently contains only the header row.

Once you add labelled `scam` and `genuine` rows to `data/seed_indian.csv` (see `README.md` for labelling rules), generate this report with:

```bash
python src/evaluate.py --show-errors --write-report
```

For v2 TF-IDF + Logistic Regression training on EMSCAD + `data/seed_indian.csv`:

```bash
pip install -r requirements-ml.txt
python src/model.py --train
```
