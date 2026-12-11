"""Scores one block of text: points, band, evidence, and what to check next.

One function, no state. Everything the tool says is traceable to a rule in
rules.py and a line of the input.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional

import analyze
import extract
import model
import rules

NEGATION_RE = re.compile(
    r"\b(no|not|never|none|without|zero|n't|do not|does not|doesn't|is not|isn't|"
    r"are not|aren't|free of|free from|not required|not applicable|not asked|"
    r"not charge|never charge|no charge)\b",
    re.IGNORECASE,
)
AFTER_NEGATION = ("is not required", "not required", "not applicable", "is never asked",
                  "is not asked", "not needed", "is free")

BANDS = ((75, "Very high"), (50, "High"), (25, "Caution"), (0, "Low"))
BAND_TEXT = {
    "Low": "No money and no data signal. Still check the company before you reply.",
    "Caution": "One or two soft flags. Verify the company, the role and the person.",
    "High": "Several flags together. Do not send documents, do not pay.",
    "Very high": "Money or OTP requested. Treat as a scam until proven otherwise.",
}

DECISIVE_FLOOR = 75

PUBLIC_CHECKS = (
    ("MCA master data", "Search the company name in the MCA register. If it is not there, stop.",
     "https://www.mca.gov.in/content/mca/global/en/mca/master-data/MDS.html"),
    ("GST taxpayer search", "Search the GSTIN, or the company's legal name, on the GST portal.",
     "https://services.gst.gov.in/services/searchtp"),
    ("Domain age", "Look the domain up on ICANN. Under six months old is a warning.",
     "https://lookup.icann.org/en/lookup"),
    ("Search the claim", "Search the company name plus \"scam\" or \"fake\", and the phone number itself.",
     "https://www.google.com/search?q="),
    ("Ask for paper", "Ask for the offer on company letterhead with CIN and an HR contact on the company website. Never pay, never share an OTP.",
     "https://cybercrime.gov.in/"),
)


def band_for(score: int) -> str:
    for floor, name in BANDS:
        if score >= floor:
            return name
    return "Low"


def _sentence(text: str, start: int, end: int) -> str:
    left = max(text.rfind(ch, 0, start) for ch in ".!?\n")
    rights = [i for i in (text.find(ch, end) for ch in ".!?\n") if i != -1]
    right = min(rights) if rights else len(text)
    s = text[left + 1:right + 1].strip()
    return s if len(s) <= 300 else s[:297] + "..."


def _negated(text: str, start: int, end: int) -> bool:
    before = text[max(0, start - 55):start]
    after = text[end:end + 35].lower()
    if NEGATION_RE.search(before):
        return True
    return any(p in after for p in AFTER_NEGATION)


def _first_match(text: str, rule: rules.Rule):
    for pat in rule.patterns:
        for m in re.finditer(pat, text, re.IGNORECASE):
            if m.group(0).strip() == "":
                continue
            return m
    return None


def company_domain(text: str) -> str:
    """The company's own domain: a corporate email domain first, then a link host."""
    corp = extract.corporate_email_domains(text)
    if corp:
        return corp[0]
    for link in extract.links(text):
        host = re.sub(r"^https?://(www\.)?", "", link).split("/")[0].lower()
        if host and "wa.me" not in host and "whatsapp" not in host and "t.me" not in host:
            return host
    return ""


def company_guess(text: str) -> str:
    m = re.search(
        r"\b([A-Z][A-Za-z&.\-]+(?:\s+[A-Z][A-Za-z&.\-]+){0,3}\s+"
        r"(?:Pvt\.?\s*Ltd\.?|Private\s+Limited|LLP|Technologies|Solutions|Services|Systems|"
        r"Consultancy|Enterprises|Infotech|Labs|Corporation|Inc\.?))\b",
        text,
    )
    return m.group(1).strip() if m else ""


def fuse_score(rules_score: int, model_prob: Optional[float], decisive: bool) -> int:
    """Fuse rules score (60%) with model probability (40%), preserving the decisive floor."""
    if model_prob is None:
        score = rules_score
    else:
        prob_pct = max(0.0, min(1.0, float(model_prob))) * 100.0
        score = int(round(0.60 * rules_score + 0.40 * prob_pct))
    score = max(0, min(100, score))
    if decisive:
        score = max(score, DECISIVE_FLOOR)
    return score


def score_text(text: str, manual: Optional[Dict[str, bool]] = None,
               company: str = "", gstin: str = "",
               use_model: bool = True,
               model_prob: Optional[float] = None) -> Dict:
    text = (text or "").replace("\r\n", "\n")
    manual = manual or {}
    company = (company or "").strip()
    gstin = (gstin or "").strip().upper()
    flags: List[Dict] = []
    suppressed: List[Dict] = []
    manual_items: List[Dict] = []

    if text.strip():
        for rule in rules.RULES:
            if rule.kind == "manual":
                checked = bool(manual.get(rule.id))
                manual_items.append({
                    "id": rule.id, "group": rule.group, "label": rule.label,
                    "points": rule.points, "why": rule.why, "link": rule.link,
                    "checked": checked,
                })
                if checked:
                    flags.append({
                        "id": rule.id, "group": rule.group, "label": rule.label,
                        "points": rule.points, "why": rule.why,
                        "evidence": "You checked this yourself.", "manual": True,
                    })
                continue

            if rule.kind == "derived":
                fn = rules.DERIVED.get(rule.id)
                quote = fn(text, text) if fn else None
                if quote:
                    flags.append({
                        "id": rule.id, "group": rule.group, "label": rule.label,
                        "points": rule.points, "why": rule.why, "evidence": quote,
                        "manual": False,
                    })
                continue

            m = _first_match(text, rule)
            if not m:
                continue
            if _negated(text, m.start(), m.end()):
                suppressed.append({
                    "id": rule.id, "label": rule.label,
                    "evidence": _sentence(text, m.start(), m.end()),
                    "reason": "negated in the text",
                })
                continue
            flags.append({
                "id": rule.id, "group": rule.group, "label": rule.label,
                "points": rule.points, "why": rule.why,
                "evidence": _sentence(text, m.start(), m.end()),
                "span": [m.start(), m.end()],
                "manual": False,
            })

    raw_total = sum(f["points"] for f in flags)
    decisive = any(rules.BY_ID[f["id"]].decisive for f in flags if f["id"] in rules.BY_ID)
    rules_score = min(100, raw_total)
    if decisive:
        rules_score = max(rules_score, DECISIVE_FLOOR)

    resolved_prob: Optional[float] = None
    if text.strip() and use_model:
        resolved_prob = model_prob if model_prob is not None else model.predict_proba(text)

    score = fuse_score(rules_score, resolved_prob, decisive) if text.strip() else 0

    by_group: Dict[str, int] = {}
    for f in flags:
        by_group[f["group"]] = by_group.get(f["group"], 0) + f["points"]

    green = []
    if extract.corporate_email_domains(text):
        green.append("Writes from a company domain: " + ", ".join(extract.corporate_email_domains(text)[:3]))
    if extract.has_cin(text):
        green.append("A CIN is printed in the text.")
    if extract.has_gstin(text):
        green.append("A GSTIN is printed in the text.")
    if extract.mentions_office(text):
        green.append("Names a team, manager, office or city.")
    if not extract.free_email_domains(text) and extract.domains(text):
        green.append("No free-mail address in the message.")

    band = band_for(score) if text.strip() else "Low"
    company = company or company_guess(text)
    domain = company_domain(text)
    gstin = gstin or extract.find_gstin(text)
    gst_state = extract.gstin_status(gstin)

    result = {
        "score": score if text.strip() else 0,
        "rules_score": rules_score if text.strip() else 0,
        "model_prob": round(resolved_prob, 4) if resolved_prob is not None else None,
        "fusion": "60% rules + 40% model" if resolved_prob is not None else "rules only",
        "raw_total": raw_total,
        "capped": raw_total > 100,
        "band": band,
        "band_text": BAND_TEXT[band],
        "decisive": decisive,
        "flags": sorted(flags, key=lambda f: (-f["points"], f["id"])),
        "suppressed": suppressed,
        "manual": manual_items,
        "green": green,
        "by_group": by_group,
        "checks": [{"name": n, "what": w, "link": l} for n, w, l in PUBLIC_CHECKS],
        "verification": {
            "gstin": gstin,
            "gstin_status": gst_state,
            "gstin_note": {
                "empty": "No GSTIN in the message or in the box.",
                "bad_format": "This is not a 15-character GSTIN.",
                "bad_checksum": "The last character does not match the checksum, so this number was invented or mistyped.",
                "checksum_ok": "The checksum is consistent. That does not mean the number is registered: open the GST portal and check.",
            }[gst_state],
            "company": company,
            "domain": domain,
            "mca_link": "https://www.mca.gov.in/content/mca/global/en/mca/master-data/MDS.html",
            "gst_link": "https://services.gst.gov.in/services/searchtp",
            "domain_link": "https://lookup.icann.org/en/lookup",
        },
        "extracted": {
            "company_guess": company,
            "domain": domain,
            "domains": extract.domains(text),
            "links": extract.links(text)[:8],
            "phones": extract.phones(text)[:5],
            "upi_ids": extract.upi_ids(text)[:5],
            "money": [raw for raw, _ in extract.money_amounts(text)][:8],
        },
        "characters": len(text),
    }
    if text.strip():
        result.update(analyze.build_analysis(text, result))
    return result
