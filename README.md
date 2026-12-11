# OfferGuard — fake internship and job detector

Paste a job post, a recruiter's message or an offer letter. You get a risk score from 0 to 100,
the rules that fired, and the exact lines in the text that fired them.

It never says a company is fake. It says how much this message looks like the patterns Indian
job scams use, quotes the lines, and tells you what to check yourself.

## What the page does

One page, two columns. On the left, the offer as text, plus optional company name and GST number
fields. On the right, the report: a verdict banner with the risk score, a recommended action, three
verification cards, then one card per signal that fired with the line that fired it.

The three verification cards are the honest version of a registry lookup:

- **GST number** is computed here. The 15th character of a GSTIN is a checksum, so an invented or
  mistyped number is caught offline, with no registry call. A correct checksum does **not** mean the
  number is registered: the card says so, and links to the GST portal for the lookup you do yourself.
- **Company listing (MCA)** and **market presence (domain age)** are tick-boxes. The tool pulls the
  company name and domain out of the text, links the register and the ICANN lookup, and adds the
  points only when you tick that you checked.

- **Text, Image, and PDF tabs** let you paste an offer directly, upload/drop/paste a screenshot
  (extracted locally if Tesseract or Windows offline OCR is available, with an image preview for
  manual transcription otherwise), or upload a PDF (selectable text extracted locally using only the
  Python standard library).

## Run it

You need Python 3.8 or newer. Nothing else: no pip install, no internet, no account.

```
python src/app.py
```

On Windows, double-click `run.bat`. On Mac or Linux, `./run.sh` both work.

It opens `http://127.0.0.1:8000/` in your browser. Paste text, press **Check it**. To open
straight into a sample, use `http://127.0.0.1:8000/?sample=1` (samples 1 to 5).

## What is in the box

```
src/rules.py       29 rules in 7 groups, points, and the two manual checks
src/extract.py     pulls out email domains, links, UPI IDs, phone numbers, money amounts
src/score.py       adds the points, fuses v2 model probability (60/40), applies decisive floor
src/model.py       optional v2 TF-IDF + LogisticRegression trainer/predictor (EMSCAD + Indian)
src/app.py         local web server (standard library only) with SQLite history logging
src/ui.html        the one page (OfferGuard)
src/evaluate.py    scores your labelled set, writes eval/holdout_report.md
data/seed_indian.csv   your labelled examples (header only until you fill it)
eval/holdout_report.md holdout confusion matrix and error analysis
samples/           5 illustrative texts for a demo, not for the dataset
tests/             unit tests for rules, scoring fusion, PDF extraction, and API endpoints
report/REPORT-TEMPLATE.md  the report skeleton, with the numbers left as placeholders
```

## How the score works

Each rule that fires adds its points. The total caps at 100.

| Band | What it means |
| --- | --- |
| 0-24 Low | No money and no data signal. Still check the company. |
| 25-49 Caution | One or two soft flags. Verify the company, the role and the person. |
| 50-74 High | Several flags together. Do not send documents, do not pay. |
| 75-100 Very high | Money or an OTP was requested. Treat as a scam until proven otherwise. |

**The decisive floor.** Any money-group hit (M1 to M5) or an OTP request (D2) pushes the score to
at least 75 on its own, whatever the other rules say. No genuine employer charges a candidate to
join, and no genuine employer needs your OTP. This is the one place the tool overrides the sum.

**Negation.** "We never ask for a fee" and "no registration fee is charged" do not fire the fee
rule. When a match is negated in its own sentence, the tool discounts it and lists it under
"considered and discounted" so you can see it was not simply missed.

**Two rules are tick-boxes, not code.** "Company missing from MCA master data" (I4) and "domain
registered under 6 months ago" (I5) need a live lookup, and there is no clean free API for either.
The tool pulls out the company name and the company domain, links you to the MCA register and
ICANN, and adds the points when you tick the box. That is honest, and it is the answer when
someone asks how the external checks work.

## Label your data

`data/seed_indian.csv` has the header and no rows. Fill it by hand:

| column | what goes in it |
| --- | --- |
| `id` | any stable label, e.g. `s001` |
| `text` | the posting or message, as plain text |
| `label` | `scam`, `genuine`, or `unsure` (unsure rows are ignored by the evaluator) |
| `source` | where it came from: `forwarded whatsapp`, `infosys careers page`, ... |
| `why` | one line: the reason for the label |
| `date` | when you collected it |

Rules for labelling:

- **Do not invent a scam message.** Copy real ones you received, or public write-ups of real ones.
  An invented example is a fabricated result, and it is the first thing a guide will pull apart.
- **Replace every phone number, email address and UPI ID with XXXX** before you save the row.
- **Keep a holdout.** The evaluator splits rows deterministically: 60% tuning, 40% holdout. Fix
  rules using the tuning rows only, then report the holdout numbers.

## Run the evaluation

```
python src/evaluate.py --show-errors
```

It prints the confusion matrix, precision, recall and F1 for the scam class, the false-positive
count on genuine postings, and the exact rows it got wrong with the rules that fired. A row counts
as "flagged" at a score of 50 or more. Copy the holdout numbers into the report.

## Limits, stated plainly

- **Rules + optional v2 classifier.** Out of the box, scoring uses the 29 explainable rules with
  zero external dependencies. Once you install `requirements-ml.txt` and train `src/model.py --train`
  on EMSCAD + `data/seed_indian.csv`, `score.py` fuses `60% rules + 40% model probability` while
  still enforcing the 75+ decisive floor on money or OTP requests.
- **English only.** Hindi and Hinglish messages, where a lot of the real ones live, are not covered.
- **Patterns, not proof.** A high score means "stop and verify". A low score means "no rule fired",
  not "this is genuine". A scammer who copies a real company's registration details can score low.
- **Two checks need a human.** MCA and domain age are done by you, not by the tool.
- **The fonts load from Google Fonts when you are online.** Offline, the page falls back to system
  fonts and everything else still works: no rule, no score and no layout depends on the network.
- **Not legal or financial advice.** If money has already moved, call 1930 or file at
  cybercrime.gov.in.

## Sources

- Vidros, Kolias, Kambourakis, "Automatic Detection of Online Recruitment Frauds", *Future Internet*
  9(1):6, 2017. doi.org/10.3390/fi9010006 (EMSCAD dataset, supported by `src/model.py`).
- I4C (MHA) advisory on fake job-offer SMS, 29 Aug 2022, cybercrime.gov.in.
- MCA master data search, mca.gov.in. GST taxpayer search, gst.gov.in. ICANN domain lookup,
  lookup.icann.org.
- Reporting: cybercrime.gov.in, helpline 1930, Chakshu on sancharsaathi.gov.in.
