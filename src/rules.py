"""The 29-rule signal library.

Seven groups, 29 rules, weighted points that add up and cap at 100.

Two rules are marked ``manual``: "company missing from MCA master data" and
"domain registered under 6 months ago" need a live lookup, and there is no
clean free API for either. The tool extracts the company name and the domain
and hands the user the exact MCA and ICANN links; the points go in when the
user ticks the box. Everything else is checked by the code.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import extract

GROUPS: Tuple[str, ...] = ("Money", "Process", "Identity", "Terms", "Pressure", "Channel", "Data")


@dataclass(frozen=True)
class Rule:
    id: str
    group: str
    label: str
    points: int
    why: str
    patterns: Tuple[str, ...] = ()
    kind: str = "regex"          # "regex" | "derived" | "manual"
    decisive: bool = False       # a hit on its own forces the score to 75+
    link: str = ""               # for manual rules: where the human checks


RULES: Tuple[Rule, ...] = (
    # ---------------------------------------------------------------- Money
    Rule("M1", "Money", "Registration, verification or security fee", 25,
         "No genuine employer charges a candidate to join.",
         patterns=(
             r"\b(registration|joining|verification|security|onboarding|processing|interview)\s*"
             r"(fee|fees|charge|charges|amount|deposit|payment)\b",
             r"\b(pay|deposit|transfer|remit)\b[^.\n]{0,60}\b(rs\.?|inr|₹)\s?[0-9][0-9,]{1,7}"
             r"[^.\n]{0,50}\b(confirm|registration|verif|onboard|seat|slot|process)",
         ), decisive=True),
    Rule("M2", "Money", "\"Refundable\" deposit or training-kit charge", 25,
         "\"Refundable\" is the word used to make a fee feel temporary.",
         patterns=(
             r"\brefundable\b[^.\n]{0,40}\b(deposit|fee|amount|charge|security)\b",
             r"\b(training|welcome|joining|starter|id)\s*[- ]?kit\b[^.\n]{0,30}\b(fee|charge|cost|rs|₹)\b",
             r"\b(fee|charge|cost)\b[^.\n]{0,20}\b(training|kit)\b",
         ), decisive=True),
    Rule("M3", "Money", "Prepaid task, recharge or \"merchant task\" to unlock work", 25,
         "Being paid to work never requires paying in first.",
         patterns=(
             r"\bpre[\- ]?paid\s*(task|order|job|work)s?\b",
             r"\bmerchant\s*task\b",
             r"\b(recharge|top[\- ]?up|deposit)\b[^.\n]{0,40}\b(wallet|account|to (start|begin|unlock))\b",
             r"\b(unlock|activate|start)\b[^.\n]{0,25}\b(task|work|order)s?\b[^.\n]{0,40}\b(pay|payment|deposit|recharge)\b",
         ), decisive=True),
    Rule("M4", "Money", "Fee deducted from the first salary before any salary is paid", 15,
         "Deducting a fee from a salary you have not been paid is a fee.",
         patterns=(
             r"\b(deduct|deducted|deduction|adjusted|adjusted against)\b[^.\n]{0,45}"
             r"\b(first|1st)\s*(salary|month|pay|payout)\b",
             r"\b(first|1st)\s*(salary|month'?s? (salary|pay))\b[^.\n]{0,45}"
             r"\b(deduct|cut|adjusted|withheld)\b",
         ), decisive=True),
    Rule("M5", "Money", "Payment asked to a personal UPI ID or wallet, not a company account", 18,
         "A company collects money into a company account.", kind="derived", decisive=True),

    # -------------------------------------------------------------- Process
    Rule("P1", "Process", "Offer or selection with no interview at all", 18,
         "Every real hiring process includes somebody assessing you.",
         patterns=(
             r"\b(no|without|skipping|skip)\s+(any\s+)?(interview|interviews|face[\- ]to[\- ]face|rounds?)\b",
             r"\bdirect\s+(joining|offer|selection|appointment)\b",
             r"\bselected\s+(directly|without\s+(any\s+)?interview)\b",
         )),
    Rule("P2", "Process", "\"Interview\" only over chat, no call and no named interviewer", 14,
         "A chat-only interview leaves nobody accountable for the decision.",
         patterns=(
             r"\binterview\b[^.\n]{0,50}\b(whatsapp|telegram|chat|text message|sms)\b",
             r"\b(whatsapp|telegram)\b[^.\n]{0,30}\binterview\b",
         )),
    Rule("P3", "Process", "Selected without ever applying", 16,
         "If you never applied, nobody reviewed an application.",
         patterns=(
             r"\b(your|you)\s+(cv|resume|profile|number)\b[^.\n]{0,50}\b(selected|shortlisted|chosen|found)\b",
             r"\bwe\s+(found|got|have)\s+your\s+(cv|resume|number|profile)\b",
             r"\b(selected|shortlisted)\b[^.\n]{0,50}\b(without|did not|didn'?t|never)\b[^.\n]{0,25}\bappl",
         )),
    Rule("P4", "Process", "Offer within hours of first contact", 8,
         "A real process takes days. An offer in hours skips the checks.",
         patterns=(
             r"\b(within|in)\s+(the\s+next\s+)?(\d{1,2}|few|two|three|four|twenty[\- ]four)\s*"
             r"(hours?|hrs?)\b[^.\n]{0,50}\b(offer|selected|joining|confirm|decision)",
             r"\boffer\b[^.\n]{0,40}\bwithin\s+\d{1,2}\s*(hours?|hrs?)\b",
             r"\bsame[\- ]day\s+(offer|joining|selection|appointment)\b",
         )),
    Rule("P5", "Process", "No reporting manager, team or office named anywhere", 8,
         "Real postings name who you report to and where you sit.", kind="derived"),

    # ------------------------------------------------------------- Identity
    Rule("I1", "Identity", "Recruiter writes from Gmail, Outlook, Yahoo or similar", 12,
         "A company that is hiring has a company address.",
         kind="derived"),
    Rule("I2", "Identity", "Domain is a lookalike of a real company", 18,
         "Lookalike domains copy trust without earning it.", kind="derived"),
    Rule("I3", "Identity", "No CIN, GSTIN or registered address given", 8,
         "A formal offer letter carries the company's registration details.", kind="derived"),
    Rule("I4", "Identity", "Company name absent from MCA master data", 14,
         "Every registered Indian company is in the MCA register. Check it yourself.",
         kind="manual", link="https://www.mca.gov.in/content/mca/global/en/mca/master-data/MDS.html"),
    Rule("I5", "Identity", "Website domain registered under 6 months ago", 10,
         "A brand-new domain behind a hiring drive is a warning, not a detail.",
         kind="manual", link="https://lookup.icann.org/en/lookup"),

    # ---------------------------------------------------------------- Terms
    Rule("T1", "Terms", "Pay far above market for a fresher, stated as fixed", 12,
         "Pay that is too high for the experience asked is the bait.", kind="derived"),
    Rule("T2", "Terms", "1 to 2 hour workday, \"no experience needed\"", 10,
         "Effort and pay that do not match reality.",
         patterns=(
             r"\b(1|2|one|two)\s*[-–]?\s*(hour|hr|hrs)\s*(of\s*)?(work|working|a day|per day|daily)\b",
             r"\bno\s+(prior\s+|previous\s+)?experience\s+(needed|required|necessary|is required)\b",
             r"\bany\s+(degree|graduate|stream)\s+(can\s+apply|welcome)\b",
         )),
    Rule("T3", "Terms", "Daily or weekly payout promised", 10,
         "Salaries are monthly. Daily payouts are how task scams run.",
         patterns=(
             r"\b(daily|weekly|every\s*day|per\s*day)\s*(payout|payouts|payment|payments|salary|income|earnings?)\b",
             r"\b(salary|payment|payout|income|earnings?)\s*(daily|weekly|every\s*day)\b",
             r"\bget\s+paid\s+(daily|weekly|every\s*day|instantly)\b",
         )),
    Rule("T4", "Terms", "Work from home + high pay + immediate joining, together", 8,
         "Each is normal. All three in one message is a pattern.", kind="derived"),

    # ------------------------------------------------------------- Pressure
    Rule("R1", "Pressure", "\"Limited seats\" or a deadline measured in hours", 8,
         "A real vacancy does not expire while you think.",
         patterns=(
             r"\blimited\s+(seats?|slots?|positions?|openings?|vacanc(?:y|ies))\b",
             r"\b(apply|reply|confirm|respond)\b[^.\n]{0,25}\bwithin\s+\d{1,2}\s*(hours?|hrs?)\b",
             r"\b(offer|registration|slot|seat)\s+expires?\b",
             r"\bonly\s+\d{1,2}\s+(seats?|slots?)\s+(left|remaining)\b",
         )),
    Rule("R2", "Pressure", "Batch code, candidate ID or \"offer expires today\"", 6,
         "Batch codes and expiry stamps are pressure dressed as process.",
         patterns=(
             r"\bbatch\s*(code|no\.?|number|id)\b",
             r"\bcandidate\s*(id|code|reference)\b",
             r"\boffer\s+expires?\s+(today|tomorrow|in\s+\d+|within)\b",
             r"\b(expires?|valid)\s+(today|tonight|in\s+\d+\s*(hours?|hrs?))\b",
         )),
    Rule("R3", "Pressure", "Repeated urgency in a short message", 6,
         "Urgency repeated is urgency manufactured.", kind="derived"),

    # -------------------------------------------------------------- Channel
    Rule("C1", "Channel", "SMS or WhatsApp with a wa.me link and a registration form", 12,
         "Recruiting over a chat link skips the company entirely.", kind="derived"),
    Rule("C2", "Channel", "Telegram group running \"tasks\" for payment", 15,
         "Telegram task groups are the standard shape of a task scam.",
         patterns=(
             r"\bt\.me/[A-Za-z0-9_]+",
             r"\bjoin\b[^.\n]{0,25}\btelegram\b",
             r"\btelegram\b[^.\n]{0,40}\b(group|channel|task|tasks|bot)\b",
         )),
    Rule("C3", "Channel", "Only contact is a personal mobile number, no company line", 6,
         "A company you can only reach on one mobile is one person.", kind="derived"),

    # ----------------------------------------------------------------- Data
    Rule("D1", "Data", "Aadhaar, PAN or bank details asked before an offer letter", 18,
         "Identity documents are for after an offer, not before an interview.",
         patterns=(
             r"\b(send|share|upload|provide|submit|attach|need|required|whatsapp)\b[^.\n]{0,45}"
             r"\b(aadhaar|aadhar|pan\s*(card|number)?|bank\s*(account|details)|passbook|"
             r"cancelled\s+cheque|ifsc)\b",
             r"\b(aadhaar|aadhar|pan\s*card|bank\s*details)\b[^.\n]{0,45}"
             r"\b(send|share|upload|provide|submit|required|needed|mandatory)\b",
         )),
    Rule("D2", "Data", "OTP requested, or a \"verification link\" that asks for a login", 25,
         "No employer needs your OTP. This is account takeover.",
         patterns=(
             r"\botp\b",
             r"\b(verification|verify|confirmation)\s+link\b",
             r"\b(login|log[\- ]?in|sign[\- ]?in)\b[^.\n]{0,30}\b(link|to\s+verify|to\s+confirm)\b",
             r"\bshare\s+(the\s+)?(code|otp|pin)\b",
         ), decisive=True),
    Rule("D3", "Data", "Photo of an ID card or a selfie with ID requested up front", 12,
         "ID photos are collected for identity theft, not for onboarding.",
         patterns=(
             r"\b(selfie|photo|picture|photograph)\b[^.\n]{0,35}\b(id|aadhaar|aadhar|pan|id\s*card)\b",
             r"\b(id|aadhaar|aadhar|pan)\s*(card)?\s*(photo|copy|front\s*(and|&)?\s*back)\b",
         )),
    Rule("D4", "Data", "Asks you to install an app or share screen to \"register\"", 10,
         "Screen sharing during onboarding is remote control of your machine.",
         patterns=(
             r"\b(install|download)\b[^.\n]{0,30}\b(app|application|apk|anydesk|teamviewer)\b",
             r"\bscreen\s*shar(e|ing)\b",
             r"\b(anydesk|teamviewer|quicksupport|rustdesk|ultraviewer)\b",
         )),
)

BY_ID: Dict[str, Rule] = {r.id: r for r in RULES}


def validate() -> None:
    """Fails loudly if the library drifts from the 29 rules / 7 groups shape."""
    assert len(RULES) == 29, f"expected 29 rules, found {len(RULES)}"
    assert len({r.id for r in RULES}) == 29, "duplicate rule id"
    for g in GROUPS:
        assert any(r.group == g for r in RULES), f"group {g} has no rules"
    for r in RULES:
        assert r.points > 0
        assert r.kind in ("regex", "derived", "manual")
        if r.kind == "regex":
            assert r.patterns, f"{r.id} has no patterns"
            for p in r.patterns:
                re.compile(p)


# --------------------------------------------------------------- derived rules
# A derived rule is a check on facts pulled out of the whole text rather than on
# one phrase: "no office named anywhere" cannot be written as a regex.

BRANDS = (
    "infosys", "tcs", "wipro", "accenture", "cognizant", "capgemini", "deloitte",
    "amazon", "google", "microsoft", "ibm", "oracle", "sap", "zoho", "flipkart",
    "swiggy", "zomato", "paytm", "hcl", "techmahindra", "mphasis", "ltts",
    "mindtree", "persistent", "cognizant", "genpact", "wns", "tata", "reliance",
)

HIRING_TOKENS = ("careers", "career", "jobs", "job", "hiring", "hr", "official",
                 "india", "apply", "recruit", "recruitment", "team")


def _d1(t: str, raw: str) -> Optional[str]:
    return None


def _levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if abs(len(a) - len(b)) > 2:
        return 3
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def lookalike_domain(text: str) -> str:
    """Returns the offending domain, or "" if nothing looks like a copy."""
    for d in extract.corporate_email_domains(text):
        reg = extract.registrable_domain(d)
        label = reg.split(".")[0]
        for brand in BRANDS:
            if label == brand:
                return ""            # exact brand domain: not a lookalike
            if _levenshtein(label, brand) == 1:
                return reg
            if brand in label:
                rest = label.replace(brand, "").strip("-.")
                if any(tok in rest for tok in HIRING_TOKENS):
                    return reg
    return ""


def monthly_pay(text: str) -> int:
    """Largest monthly-looking rupee figure in the text, 0 if none."""
    best = 0
    low = text.lower()
    for raw, val in extract.money_amounts(text):
        if val < 3000:
            continue
        idx = low.find(raw.lower())
        window = low[max(0, idx - 60): idx + 60] if idx >= 0 else low
        if any(w in window for w in ("month", "monthly", "pm", "per month", "/month", "stipend")):
            best = max(best, val)
    return best


WALLET_WORDS = ("gpay", "google pay", "phonepe", "paytm", "upi", "wallet", "bhim")
PAY_VERBS = ("pay", "payment", "payments", "send", "transfer", "deposit", "charge", "charged", "collect", "accepted")


def _derived(rid: str, text: str) -> Optional[str]:
    low = text.lower()
    if rid == "M5":
        upi = extract.upi_ids(text)
        if upi:
            return "Payment asked to a personal UPI ID: " + upi[0]
        for m in re.finditer(r"\b(" + "|".join(WALLET_WORDS) + r")\b", low):
            window = low[max(0, m.start() - 70): m.end() + 70]
            if any(v in window for v in PAY_VERBS):
                return "Payment routed through a wallet or UPI app: " + m.group(1)
        return None
    if rid == "P5":
        if len(text) >= 280 and not extract.mentions_office(text):
            return "No reporting manager, team, office or city named anywhere in the message."
        return None
    if rid == "I1":
        free = extract.free_email_domains(text)
        if free:
            return "Recruiter writes from " + ", ".join(free[:3])
        return None
    if rid == "I2":
        d = lookalike_domain(text)
        if d:
            return "Domain looks like a copy of a real company: " + d
        return None
    if rid == "I3":
        formal = any(w in low for w in ("offer letter", "appointment letter", "confirmation letter",
                                        "welcome package", "employment agreement", "joining letter"))
        if formal and not (extract.has_cin(text) or extract.has_gstin(text)):
            return "Formal offer text with no CIN, GSTIN or registered address in it."
        return None
    if rid == "T1":
        pay = monthly_pay(text)
        fresher = any(w in low for w in ("fresher", "fresh graduate", "no experience",
                                         "final year", "any degree", "graduate trainee", "intern"))
        if pay >= 60000 and fresher:
            return f"Rs {pay:,} a month offered to a fresher with no experience required."
        return None
    if rid == "T4":
        wfh = any(w in low for w in ("work from home", "work-from-home", "wfh", "remote"))
        high = monthly_pay(text) >= 50000
        immediate = any(w in low for w in ("immediate joining", "join immediately", "immediate start",
                                           "joining immediately", "start today"))
        if wfh and high and immediate:
            return "Work from home, high pay and immediate joining all in the same message."
        return None
    if rid == "R3":
        cues = ("immediately", "urgent", "urgently", "hurry", "today", "tonight", "asap",
                "last chance", "limited", "right away", "expires", "final call")
        hits = [c for c in cues if c in low]
        if len(hits) >= 3 and len(text) <= 1500:
            return "Urgency repeated: " + ", ".join(hits[:5])
        return None
    if rid == "C1":
        lk = " ".join(extract.links(text)).lower()
        if "wa.me/" in lk or "chat.whatsapp.com" in lk or "api.whatsapp.com" in lk:
            if any(w in low for w in ("register", "registration", "form", "apply", "fill")):
                return "WhatsApp link plus a registration step."
            return "WhatsApp link as the only way to respond."
        return None
    if rid == "C3":
        ph = extract.phones(text)
        if ph and not extract.corporate_email_domains(text):
            if not any(w in low for w in ("landline", "office number", "board line", "1800", "helpline")):
                return "Only contact given is a personal mobile: " + ph[0]
        return None
    return None


DERIVED: Dict[str, Callable[[str, str], Optional[str]]] = {
    r.id: (lambda t, raw, rid=r.id: _derived(rid, raw))
    for r in RULES if r.kind == "derived"
}
