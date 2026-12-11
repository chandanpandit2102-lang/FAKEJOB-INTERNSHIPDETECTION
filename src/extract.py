"""Pulls the facts the rules need out of a block of text.

Everything here is plain standard-library Python: no pandas, no scikit-learn,
no installs. That is deliberate - the tool has to run on a laptop with nothing
set up on it.
"""
from __future__ import annotations

import re
from typing import List, Tuple

FREE_EMAIL_DOMAINS = {
    "gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.in", "yahoo.in",
    "outlook.com", "hotmail.com", "live.com", "rediffmail.com", "protonmail.com",
    "proton.me", "aol.com", "mail.com", "icloud.com", "ymail.com", "zohomail.com",
}

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@([A-Za-z0-9.\-]+\.[A-Za-z]{2,})")
URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>\"')]+", re.IGNORECASE)
UPI_RE = re.compile(
    r"\b[A-Za-z0-9._\-]{2,}@(?:oksbi|okaxis|okhdfcbank|okicici|ybl|paytm|ibl|axl|"
    r"upi|apl|airtel|fbl|jupiteraxis|naviaxis|sliceaxis|axisb|hsbc)\b",
    re.IGNORECASE,
)
PHONE_RE = re.compile(r"(?:\+91[\s\-]?)?\b[6-9]\d{9}\b")
MONEY_RE = re.compile(
    r"(?:₹|rs\.?|inr)\s?([0-9][0-9,]*(?:\.\d{1,2})?)\s?(k|thousand|lakh|lac|cr|crore)?",
    re.IGNORECASE,
)
CIN_RE = re.compile(r"\b[LU]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6}\b")
GSTIN_RE = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]Z[A-Z0-9]\b")
# A full GSTIN: 2 digit state code, 5 letter PAN, 4 digits, 1 letter, 1 alphanumeric,
# the letter Z, then the checksum character. The last character is a real checksum,
# so a typo or an invented number can be caught offline, without any registry call.
GSTIN_FULL_RE = re.compile(r"\b[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")
GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

OFFICE_WORDS = (
    "office", "headquarters", "head office", "branch", "campus", "address",
    "reporting manager", "reporting to", "manager", "team of", "our team",
    "location", "onsite", "on-site", "work from office", "hybrid",
    "bengaluru", "bangalore", "hyderabad", "pune", "chennai", "mumbai", "delhi",
    "noida", "gurgaon", "gurugram", "kolkata", "ahmedabad", "kochi", "coimbatore",
)

WINDOWS = [
    "bengaluru", "bangalore", "hyderabad", "pune", "chennai", "mumbai", "delhi",
    "noida", "gurgaon", "gurugram", "kolkata", "ahmedabad", "kochi", "coimbatore",
]


def domains(text: str) -> List[str]:
    out = []
    for m in EMAIL_RE.finditer(text):
        d = m.group(1).lower().strip(".")
        if d not in out:
            out.append(d)
    return out


def emails(text: str) -> List[str]:
    return [m.group(0) for m in EMAIL_RE.finditer(text)]


def free_email_domains(text: str) -> List[str]:
    return [d for d in domains(text) if d in FREE_EMAIL_DOMAINS]


def corporate_email_domains(text: str) -> List[str]:
    return [d for d in domains(text) if d not in FREE_EMAIL_DOMAINS]


def links(text: str) -> List[str]:
    return [m.group(0).rstrip(".,);") for m in URL_RE.finditer(text)]


def upi_ids(text: str) -> List[str]:
    return [m.group(0) for m in UPI_RE.finditer(text)]


def phones(text: str) -> List[str]:
    return [m.group(0).strip() for m in PHONE_RE.finditer(text)]


def money_amounts(text: str) -> List[Tuple[str, int]]:
    """Returns (raw, value_in_rupees) for each money-looking token."""
    out = []
    for m in MONEY_RE.finditer(text):
        raw_num = m.group(1).replace(",", "")
        try:
            val = float(raw_num)
        except ValueError:
            continue
        unit = (m.group(2) or "").lower()
        if unit in ("k", "thousand"):
            val *= 1000
        elif unit in ("lakh", "lac"):
            val *= 100000
        elif unit in ("cr", "crore"):
            val *= 10000000
        out.append((m.group(0).strip(), int(val)))
    return out


def gstin_checksum_ok(gstin: str) -> bool:
    """True when the 15th character is the correct checksum for the first 14."""
    g = (gstin or "").strip().upper()
    if len(g) != 15 or any(c not in GSTIN_CHARS for c in g):
        return False
    total = 0
    for i, ch in enumerate(g[:14]):
        value = GSTIN_CHARS.index(ch)
        factor = 1 if i % 2 == 0 else 2
        product = value * factor
        total += product // 36 + product % 36
    return GSTIN_CHARS[(36 - total % 36) % 36] == g[14]


def gstin_status(gstin: str) -> str:
    """'empty', 'bad_format', 'bad_checksum' or 'checksum_ok'.

    checksum_ok means the number is internally consistent. It does NOT mean the
    number is registered to anybody: only the GST portal can say that.
    """
    g = (gstin or "").strip().upper()
    if not g:
        return "empty"
    if not GSTIN_FULL_RE.fullmatch(g):
        return "bad_format"
    return "checksum_ok" if gstin_checksum_ok(g) else "bad_checksum"


def find_gstin(text: str) -> str:
    m = GSTIN_FULL_RE.search((text or "").upper())
    return m.group(0) if m else ""


def has_cin(text: str) -> bool:
    return bool(CIN_RE.search(text))


def has_gstin(text: str) -> bool:
    return bool(GSTIN_RE.search(text))


def mentions_office(text: str) -> bool:
    low = text.lower()
    return any(w in low for w in OFFICE_WORDS)


def mentions_window(text: str) -> bool:
    low = text.lower()
    return any(w in low for w in WINDOWS)


def registrable_domain(domain: str) -> str:
    """Good enough for the domains this tool sees: keeps the last two labels."""
    parts = [p for p in domain.lower().split(".") if p]
    if len(parts) >= 2:
        return ".".join(parts[-2:])
    return domain.lower()


def first_domain(text: str) -> str:
    ds = domains(text)
    return ds[0] if ds else ""


def detect_document_type(text: str) -> str:
    """Classify the uploaded text into internship_offer, job_offer, recruitment_email, or job_description."""
    low = (text or "").lower()
    is_intern = "intern" in low or "stipend" in low
    is_offer = any(k in low for k in (
        "offer letter", "congratulations", "selected for", "pleased to offer",
        "confirm your seat", "joining date", "offer of employment", "date of joining",
    ))
    is_email = any(k in low for k in ("dear ", "regards,", "sincerely,", "subject:", "hi, i am", "hello "))
    if is_intern and is_offer:
        return "internship_offer"
    if is_offer:
        return "job_offer"
    if is_email:
        return "recruitment_email"
    return "job_description"


def recruiter_names(text: str) -> List[str]:
    patterns = [
        r"(?:i am|this is|myself)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\s+(?:from|at|with)\b",
        r"(?:regards|sincerely|thanks|warm regards),?\s*\n+\s*([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)",
        r"(?:recruiter|hr|hiring manager|contact person)\s*[:\-]\s*([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)",
    ]
    out: List[str] = []
    for pat in patterns:
        for m in re.finditer(pat, text or ""):
            name = m.group(1).strip()
            if name and name not in out and name.lower() not in ("team", "hr", "hiring"):
                out.append(name)
    return out[:3]


def job_titles(text: str) -> List[str]:
    patterns = [
        r"(?:selected for|offer for|role of|position of|hiring for|opening for)\s+(?:a|an|the)?\s*([A-Za-z][A-Za-z0-9 /&\-]{2,48}?(?:intern(?:ship)?|engineer|developer|analyst|executive|trainee|associate|manager|designer|consultant))",
        r"^([A-Z][A-Za-z0-9 /&\-]{2,48}?(?:Intern(?:ship)?|Engineer|Developer|Analyst|Executive|Trainee|Associate|Manager))\b",
    ]
    out: List[str] = []
    for pat in patterns:
        for m in re.finditer(pat, text or "", re.IGNORECASE | re.MULTILINE):
            title = re.sub(r"\s+", " ", m.group(1)).strip(" .,-:")
            if title and title.lower() not in [x.lower() for x in out]:
                out.append(title)
    return out[:3]


def joining_dates(text: str) -> List[str]:
    patterns = [
        r"(?:joining date|date of joining|start date|join on|commencing on)\s*[:\-]?\s*([A-Za-z0-9,/\-\s]{4,24})",
        r"\b(\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{2,4})\b",
        r"\b(immediate\s+joining)\b",
    ]
    out: List[str] = []
    for pat in patterns:
        for m in re.finditer(pat, text or "", re.IGNORECASE):
            val = re.sub(r"\s+", " ", m.group(1)).strip(" .,:;-")
            if val and val not in out:
                out.append(val)
    return out[:3]


def durations(text: str) -> List[str]:
    out: List[str] = []
    for m in re.finditer(r"\b(\d{1,2}\s*(?:-|to)?\s*(?:week|weeks|month|months|year|years))\b", text or "", re.IGNORECASE):
        val = re.sub(r"\s+", " ", m.group(1)).strip()
        if val not in out:
            out.append(val)
    return out[:3]


def office_locations(text: str) -> List[str]:
    low = (text or "").lower()
    found = [w.title() for w in WINDOWS if w in low]
    return list(dict.fromkeys(found))[:4]


def grammar_issues(text: str) -> List[str]:
    issues: List[str] = []
    if re.search(r"!{2,}", text or ""):
        issues.append("Repeated exclamation marks (e.g. '!!') used for emphasis.")
    caps = re.findall(r"\b[A-Z]{5,}\b", text or "")
    # Ignore standard acronyms like GSTIN, INDIA, LIMITED
    caps = [c for c in caps if c not in {"GSTIN", "INDIA", "LIMITED", "URGENT", "HTTPS"}][:3]
    if len(re.findall(r"\b(?:URGENT|CONGRATULATIONS|GUARANTEED|LIMITED|IMMEDIATE|HIRING)\b", text or "")) >= 2:
        issues.append("Multiple ALL-CAPS urgency/marketing words.")
    if re.search(r"\b(?:kindly\s+do\s+the\s+needful|revert\s+back\s+urgent|pay\s+fast)\b", text or "", re.IGNORECASE):
        issues.append("Non-standard phrasing typical of mass-forwarded templates.")
    return issues
