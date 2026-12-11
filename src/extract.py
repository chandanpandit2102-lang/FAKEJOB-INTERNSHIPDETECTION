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
