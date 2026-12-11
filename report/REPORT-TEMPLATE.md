# Fake internship and job detector — report template

**How to use this file.** Replace every `{{...}}` with your own text. Every number in section 5
comes from `python src/evaluate.py --show-errors`. Do not type a number you did not read off that
output: a guide can rerun the script, and a number that does not match is worse than no number.
Paste the whole thing into your college's format afterwards; the section order matches the usual
mini-project template.

---

## Title

**Fake internship and job detector: a rule-based risk scorer for fraudulent Indian job offers**

{{Your name}}, {{USN}}, B.E. Electrical and Electronics Engineering, {{college}}
Guide: {{guide's name}} · {{month year}}

## Abstract

Job and internship scams aimed at Indian students rarely look like fraud in the text. They look
like an offer: a role, a stipend, a start date, and one small payment or one document that has to
be sent before anything else happens. This project builds a detector for that pattern. It takes a
job post, a recruiter's message or an offer letter as plain text and returns a risk score from 0 to
100, the individual red-flag rules that fired, and the exact lines in the input that fired them.
The tool implements 29 weighted rules across seven groups (money, process, identity, terms,
pressure, channel and data), two of which are completed by a human check against the MCA register
and an ICANN domain lookup. It was evaluated on {{HOLDOUT_N}} held-out labelled examples and
reached precision {{PRECISION}}, recall {{RECALL}} and F1 {{F1}} for the scam class, with
{{FP}} false positives out of {{GENUINE_N}} genuine postings. Every output is traceable to a rule
and a quoted line, so the tool reports risk and evidence rather than an accusation.

## 1. Introduction

Students applying for internships in India receive offers over WhatsApp, SMS and email that are
built to look ordinary. The tell is not the language. It is a small set of structural facts: money
asked for before hiring, a selection with no interview, a recruiter writing from a free mail
address, a domain registered weeks ago, an OTP requested "for verification".

{{Two or three sentences of your own: why you picked this topic. You have first-hand examples —
the Axonbloom confirmation that asked for Rs 1,588, and the Net SOLUTIONS reminder with no role and
no office named. Say that here, without naming the companies if you prefer.}}

The objective is a tool that answers three questions at once: how much does this message look like
the scam pattern, which specific signals made it look that way, and what should the reader check
before replying. The design constraint follows from the third question: every point in the score
must be traceable to a rule and a line of the input.

## 2. Related work

- Vidros, Kolias and Kambourakis (2017) released EMSCAD, 17,880 job ads of which 866 are
  fraudulent, and showed that text classification separates the two well. The dataset is
  English-language job-board advertising from 2012-2014 in the US, UK and Australia, so it does not
  contain the WhatsApp and Telegram patterns common in India. This project does not train on it;
  it is cited as the reference point for what a data-driven version would look like.
- {{Second reference: pick one paper you have actually read on fake job posting detection or
  online recruitment fraud, and write two sentences on what it does and how it differs from this
  one. Do not cite anything you have not opened.}}

The gap this project works in: explainable, India-specific, and cheap enough to run offline.

## 3. Method

**Input.** Free text: a posting, a message or an offer letter. No scraping, no file formats beyond
what the user pastes.

**Extraction.** `src/extract.py` pulls out email domains, links, UPI handles, Indian mobile
numbers, rupee amounts, and the presence of a CIN or GSTIN.

**Rules.** `src/rules.py` holds 29 rules in 7 groups. Eighteen are regular-expression checks on the
text, nine are derived checks over extracted facts (for example "no team, manager, office or city
named anywhere"), and two are manual checks against the MCA register and an ICANN domain lookup.
Points are weighted 6 to 25.

**Scoring.** Points add up and cap at 100. Two design decisions matter:

1. *The decisive floor.* A hit in the money group, or an OTP request, forces the score to at least
   75 whatever the total is. The reasoning is in the domain, not the arithmetic: a genuine employer
   does not charge a candidate to join, and does not need a candidate's OTP.
2. *Negation.* A match inside a negated sentence ("we never ask for a fee") is discounted and
   reported separately, so the tool does not flag the honest disclaimer that genuine postings
   usually carry. {{Count of negated matches in your set: run the samples and count them.}}

**Bands.** 0-24 low, 25-49 caution, 50-74 high, 75-100 very high. The tool never prints that a
company is fraudulent; it prints risk, reasons, and what to check.

**Output.** A score, a band, the fired rules with their points and the quoted sentence for each,
the manual checks, signals in the message's favour, and five public verification steps.

## 4. Dataset

{{N_TOTAL}} labelled examples collected by hand: {{SCAM_N}} scam and {{GENUINE_N}} genuine, plus
{{UNSURE_N}} marked unsure and excluded.

- Scam examples: {{where they came from — forwarded messages you received, the I4C advisory
  patterns, public write-ups}}.
- Genuine examples: {{company careers pages you copied by hand — which ones}}.
- Every phone number, email address and UPI ID was replaced with XXXX before saving.

The rows are in `data/seed_indian.csv` with the columns `id, text, label, source, why, date`. The
`why` column holds the reason for each label, so the labelling is auditable.

The evaluator splits the rows deterministically into 60% tuning and 40% holdout. Rules were
adjusted using the tuning rows only. A row counts as "flagged" at a score of 50 or above.

## 5. Results

Held-out rows: **{{HOLDOUT_N}}** ({{HOLDOUT_SCAM}} scam, {{HOLDOUT_GENUINE}} genuine).

| | predicted scam | predicted not scam |
| --- | --- | --- |
| **actually scam** | {{TP}} | {{FN}} |
| **actually genuine** | {{FP}} | {{TN}} |

| metric | value |
| --- | --- |
| precision (scam class) | {{PRECISION}} |
| recall (scam class) | {{RECALL}} |
| F1 (scam class) | {{F1}} |
| false positives on genuine postings | {{FP}} of {{HOLDOUT_GENUINE}} |

{{One paragraph of your own reading these numbers. If recall is higher than precision, say what
that means: the tool is tuned to catch scams and accepts that it will occasionally raise a caution
on a real posting.}}

## 6. Error analysis

{{Pick three rows the tool got wrong, one per paragraph. For each: the label, the score, the rules
that fired, and one sentence on why the rules missed or over-fired. The most useful mistakes are a
genuine posting that scored high (what phrasing tripped it?) and a scam that scored low (what did
it avoid saying?).}}

## 7. Limits

- Rules only: there is no trained classifier. A model trained on labelled examples would catch
  phrasings the rules do not anticipate, at the cost of explainability. This version chooses
  explainability.
- English only. Hindi and Hinglish messages are not covered.
- Patterns, not proof. A scammer who copies a real company's registration details can score low,
  and a genuine small firm with a Gmail address scores a caution it does not deserve.
- Two checks need a human: MCA registration and domain age have no clean free API, so they are
  presented as guided lookups rather than automated checks.
- The labelled set is small and self-collected, so the results are indicative rather than
  generalisable.

## 8. Future scope

- Train a classifier (TF-IDF with logistic regression, `class_weight='balanced'`) on EMSCAD and
  fine-tune on the Indian rows, then fuse model probability with the rule score and compare
  precision and recall against the rules alone.
- Hinglish and Hindi input, which is where most of the real messages are.
- Live MCA and GSTIN lookup if a usable data source is found.
- A browser extension that scores a posting in place, and a forwarded-message checker for WhatsApp.

## 9. References

1. Vidros, S., Kolias, C., Kambourakis, G. (2017). Automatic Detection of Online Recruitment
   Frauds: Characteristics, Methods, and a Public Dataset. *Future Internet*, 9(1), 6.
   https://doi.org/10.3390/fi9010006
2. {{your second reference, in your college's citation style}}
3. Indian Cyber Crime Coordination Centre (I4C), Ministry of Home Affairs. *Advisory: fraudsters
   sending fake job offer SMSs to perpetrate cyber crime*, 29 August 2022. cybercrime.gov.in
4. Ministry of Corporate Affairs, master data search. mca.gov.in
5. ICANN registration data lookup. lookup.icann.org

## Appendix A — the 29 rules

| Group | Signal | Points |
| --- | --- | --- |
| Money | Registration, verification or "security" fee | 25 |
| Money | "Refundable" deposit or training-kit charge | 25 |
| Money | Prepaid task, recharge or "merchant task" to unlock work | 25 |
| Money | Fee deducted from the first salary before any salary is paid | 15 |
| Money | Payment asked to a personal UPI ID or wallet, not a company account | 18 |
| Process | Offer or selection with no interview at all | 18 |
| Process | "Interview" only over chat, no call and no named interviewer | 14 |
| Process | Selected without ever applying | 16 |
| Process | Offer within hours of first contact | 8 |
| Process | No reporting manager, team or office named anywhere | 8 |
| Identity | Recruiter writes from Gmail, Outlook, Yahoo or similar | 12 |
| Identity | Domain is a lookalike of a real company | 18 |
| Identity | No CIN, GSTIN or registered address given | 8 |
| Identity | Company name absent from MCA master data *(manual check)* | 14 |
| Identity | Website domain registered under 6 months ago *(manual check)* | 10 |
| Terms | Pay far above market for a fresher, stated as fixed | 12 |
| Terms | 1 to 2 hour workday, "no experience needed" | 10 |
| Terms | Daily or weekly payout promised | 10 |
| Terms | Work from home + high pay + immediate joining, together | 8 |
| Pressure | "Limited seats" or a deadline measured in hours | 8 |
| Pressure | Batch code, candidate ID or "offer expires today" | 6 |
| Pressure | Repeated urgency in a short message | 6 |
| Channel | SMS or WhatsApp with a wa.me link and a registration form | 12 |
| Channel | Telegram group running "tasks" for payment | 15 |
| Channel | Only contact is a personal mobile number, no company line | 6 |
| Data | Aadhaar, PAN or bank details asked before an offer letter | 18 |
| Data | OTP requested, or a "verification link" that asks for a login | 25 |
| Data | Photo of an ID card or a selfie with ID requested up front | 12 |
| Data | Asks you to install an app or share screen to "register" | 10 |
