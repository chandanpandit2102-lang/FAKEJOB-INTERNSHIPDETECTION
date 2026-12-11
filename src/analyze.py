"""15-parameter NLP analysis, checklists, and automated recommendations for OfferGuard.

Builds on extract.py and score.py without altering the 29-rule scoring engine.
Missing information is classified as 'missing' (Yellow) or 'unverified' ('Could Not Verify'),
never automatically treated as fraudulent.
"""
from __future__ import annotations

import re
from typing import Dict, List

import extract

DOC_TYPE_LABELS = {
    "internship_offer": "Internship Offer",
    "job_offer": "Job Offer",
    "recruitment_email": "Recruitment Email",
    "job_description": "Job Description",
}


def genuineness_band(gen_score: int) -> str:
    if gen_score >= 80:
        return "Higher confidence in legitimacy"
    if gen_score >= 60:
        return "Requires additional verification"
    if gen_score >= 40:
        return "Suspicious offer"
    return "High fraud risk"


def _flag_ids(result: Dict) -> set:
    return {f["id"] for f in result.get("flags", [])}


def _flag_by_id(result: Dict) -> Dict[str, Dict]:
    return {f["id"]: f for f in result.get("flags", [])}


def build_analysis(text: str, result: Dict) -> Dict:
    """Produce document type, entities, 15-parameter evaluation, 3 checklists, and recommendations."""
    text = text or ""
    low = text.lower()
    fids = _flag_ids(result)
    fmap = _flag_by_id(result)
    ver = result.get("verification", {})
    ext = result.get("extracted", {})

    doc_type = extract.detect_document_type(text)
    company = ver.get("company") or ""
    domain = ver.get("domain") or ""
    gstin = ver.get("gstin") or ""
    gst_status = ver.get("gstin_status") or "empty"
    has_cin = extract.has_cin(text)

    recruiters = extract.recruiter_names(text)
    titles = extract.job_titles(text)
    emails = extract.emails(text)
    free_domains = extract.free_email_domains(text)
    corp_domains = extract.corporate_email_domains(text)
    phones = extract.phones(text)
    links = extract.links(text)
    money = extract.money_amounts(text)
    joining = extract.joining_dates(text)
    durations = extract.durations(text)
    locations = extract.office_locations(text)
    grammar = extract.grammar_issues(text)

    manual_i4 = any(m["id"] == "I4" and m.get("checked") for m in result.get("manual", []))
    manual_i5 = any(m["id"] == "I5" and m.get("checked") for m in result.get("manual", []))

    params: List[Dict] = []

    def add(pid: str, name: str, status: str, value: str, score: int,
            reason: str, recommendation: str, source: str, relevant: bool = True) -> None:
        params.append({
            "id": pid,
            "name": name,
            "status": status,
            "relevant": relevant,
            "value": value or "Not provided",
            "score": score,
            "reason": reason,
            "recommendation": recommendation,
            "source": source,
        })

    # P1: Company name verification
    if manual_i4:
        add("P1", "Company name verification", "suspicious", company or "Not listed", 15,
            "Marked as not found in the MCA master data register.",
            "Do not proceed until the company's legal entity and CIN are verified on mca.gov.in.",
            "User-verified MCA Check")
    elif company:
        add("P1", "Company name verification", "unverified", company, 60,
            f"Company name '{company}' was extracted, but live MCA registry lookup is unavailable here (Could Not Verify).",
            "Verify the legal entity name and CIN directly on mca.gov.in.",
            "Local NLP — Could Not Verify (MCA)")
    else:
        add("P1", "Company name verification", "missing", "Not provided", 50,
            "No registered company name was detected in the text.",
            "Ask for the full legal company name and CIN before sharing documents.",
            "Local NLP")

    # P2: Company website authenticity
    if "I2" in fids:
        add("P2", "Company website authenticity", "suspicious", domain or ", ".join(links[:2]), 15,
            fmap["I2"]["why"],
            "Compare the domain character-by-character against the company's official website.",
            "Rule I2 (Domain Check)")
    elif manual_i5:
        add("P2", "Company website authenticity", "suspicious", domain or "Recently registered", 20,
            "Marked as domain registered under 6 months ago.",
            "Treat newly registered domains behind mass hiring drives with caution.",
            "User-verified ICANN Check")
    elif domain:
        add("P2", "Company website authenticity", "unverified", domain, 65,
            f"Domain '{domain}' was found, but domain age and ownership could not be queried automatically (Could Not Verify).",
            "Check domain age on lookup.icann.org and confirm the official careers page.",
            "Local NLP — Could Not Verify (ICANN)")
    else:
        add("P2", "Company website authenticity", "missing", "Not provided", 50,
            "No company website or corporate domain was found.",
            "Request the official company website URL and verify it independently.",
            "Local NLP")

    # P3: Official email domain verification
    if "I1" in fids or free_domains:
        add("P3", "Official email domain verification", "suspicious", ", ".join(emails[:2]) or ", ".join(free_domains), 20,
            "Recruiter uses a free webmail provider (e.g. Gmail/Yahoo/Outlook) instead of a corporate domain.",
            "Verify the recruiter through the official company website or corporate email.",
            "Rule I1 & Email Extractor")
    elif corp_domains:
        add("P3", "Official email domain verification", "correct", ", ".join(emails[:2]) or ", ".join(corp_domains), 90,
            f"Uses a corporate email domain ({', '.join(corp_domains[:2])}) rather than free webmail.",
            "Confirm the email domain matches the official company website.",
            "Email Domain Extractor")
    else:
        add("P3", "Official email domain verification", "missing", "Not provided", 50,
            "No email address was found in the message.",
            "Ask for an official corporate email contact.",
            "Email Extractor")

    # P4: Recruiter contact information
    if "C3" in fids:
        add("P4", "Recruiter contact information", "suspicious", ", ".join(phones[:2]) or "Personal mobile only", 30,
            fmap["C3"]["why"],
            "Verify the recruiter's identity on the company's official site or LinkedIn.",
            "Rule C3")
    elif recruiters and (corp_domains or phones):
        add("P4", "Recruiter contact information", "correct", f"{', '.join(recruiters)} ({', '.join(phones[:1] or corp_domains[:1])})", 85,
            "Named recruiter and contact details are present.",
            "Cross-check the recruiter's name on the official company directory.",
            "Local NLP")
    else:
        add("P4", "Recruiter contact information", "missing", ", ".join(phones[:2]) if phones else "Not provided", 50,
            "Recruiter name or official HR contact line is missing.",
            "Request the hiring manager's full name and official HR contact.",
            "Local NLP")

    # P5: Job or internship description authenticity
    if "C2" in fids or "T4" in fids:
        why = fmap.get("C2", fmap.get("T4", {})).get("why", "Matches known task/WFH scam phrasing.")
        add("P5", "Job or internship description authenticity", "suspicious", ", ".join(titles) or "Matches scam pattern", 20,
            why, "Compare the role description against genuine postings on the company's official careers page.",
            "Rules C2 / T4")
    elif titles and len(text.strip()) >= 120:
        add("P5", "Job or internship description authenticity", "correct", ", ".join(titles), 85,
            "Describes a concrete role with standard posting structure.",
            "No action needed; still verify on the company's careers page.",
            "Local NLP")
    else:
        add("P5", "Job or internship description authenticity", "missing", ", ".join(titles) or "Brief / unclear", 55,
            "Role title or detailed description is brief or missing.",
            "Request a complete written job/internship description.",
            "Local NLP")

    # P6: Salary or stipend abnormalities
    if "T1" in fids or "T3" in fids:
        why = fmap.get("T1", fmap.get("T3", {})).get("why", "Unrealistic or daily/weekly payout claim.")
        add("P6", "Salary or stipend abnormalities", "suspicious", ", ".join(r for r, _ in money[:3]) or "Abnormal terms", 20,
            why, "Request written compensation terms on company letterhead and compare with market rates.",
            "Rules T1 / T3")
    elif money:
        add("P6", "Salary or stipend abnormalities", "correct", ", ".join(r for r, _ in money[:3]), 85,
            "Compensation/stipend is stated without abnormal payout red flags.",
            "Confirm stipend/CTC breakdown in the formal offer letter.",
            "Money Extractor")
    else:
        add("P6", "Salary or stipend abnormalities", "missing", "Not provided", 55,
            "No salary or stipend figure was mentioned.",
            "Ask for written compensation or stipend details before accepting.",
            "Money Extractor")

    # P7: Registration fee or payment demands
    money_hits = [fid for fid in ("M1", "M2", "M3", "M4", "M5") if fid in fids]
    if money_hits:
        first = fmap[money_hits[0]]
        add("P7", "Registration fee or payment demands", "suspicious", first["evidence"][:120], 0,
            first["why"],
            "Do not pay any registration, deposit, or training fee. Genuine employers never charge candidates.",
            f"Decisive Rule {', '.join(money_hits)}")
    else:
        add("P7", "Registration fee or payment demands", "correct", "No fee demanded", 95,
            "No registration fee, security deposit, or upfront payment demand was detected.",
            "Never pay any fee later in the onboarding process.",
            "Money Rules M1-M5")

    # P8: Interview and selection process
    proc_hits = [fid for fid in ("P1", "P2", "P3", "P4") if fid in fids]
    if proc_hits:
        first = fmap[proc_hits[0]]
        add("P8", "Interview and selection process", "suspicious", first["label"], 20,
            first["why"],
            "Expect a live video/in-person technical or HR interview with a named interviewer.",
            f"Rules {', '.join(proc_hits)}")
    elif any(k in low for k in ("interview", "assessment", "technical round", "hr round")):
        add("P8", "Interview and selection process", "correct", "Interview process mentioned", 85,
            "Mentions a standard interview or assessment step.",
            "Verify the interviewer's identity before joining the call.",
            "Local NLP")
    else:
        add("P8", "Interview and selection process", "missing", "Not specified", 55,
            "Selection or interview stages are not described.",
            "Ask for the interview schedule and interviewer details.",
            "Local NLP")

    # P9: Company address verification
    if locations or extract.mentions_office(text):
        add("P9", "Company address verification", "correct", ", ".join(locations) if locations else "Office/team mentioned", 80,
            "Mentions a physical office, city, or reporting team.",
            "Verify the street address on Google Maps and the company's official website.",
            "Local NLP")
    else:
        add("P9", "Company address verification", "missing", "Not provided", 50,
            "No office location, city, or physical address was found.",
            "Verify the company's registered address through an independent official source.",
            "Local NLP")

    # P10: Offer letter formatting and consistency (only relevant for offer letters)
    is_offer_doc = doc_type in ("internship_offer", "job_offer")
    if not is_offer_doc:
        add("P10", "Offer letter formatting and consistency", "not_applicable", "N/A (not an offer letter)", 100,
            f"Skipped because the document was detected as a {DOC_TYPE_LABELS[doc_type]}.",
            "No action needed.", "Auto Parameter Selector", relevant=False)
    elif has_cin or gst_status == "checksum_ok":
        add("P10", "Offer letter formatting and consistency", "correct", "Contains registration ID & structured fields", 85,
            "Includes formal identifiers consistent with an offer document.",
            "Confirm letterhead, signatory title, and joining terms.",
            "Local NLP")
    else:
        add("P10", "Offer letter formatting and consistency", "missing", "Missing formal offer identifiers", 55,
            "Lacks formal offer-letter markers such as CIN, letterhead details, or joining terms.",
            "Request a formal offer letter on official company letterhead.",
            "Local NLP")

    # P11: Grammatical errors and suspicious language
    press_hits = [fid for fid in ("R1", "R2", "R3") if fid in fids]
    if grammar or press_hits:
        detail = "; ".join(grammar) if grammar else fmap[press_hits[0]]["why"]
        add("P11", "Grammatical errors and suspicious language", "suspicious",
            grammar[0] if grammar else fmap[press_hits[0]]["label"], 25,
            detail,
            "Genuine HR teams rarely use high-pressure deadlines or spammy formatting.",
            "NLP Style & Pressure Rules")
    else:
        add("P11", "Grammatical errors and suspicious language", "correct", "Neutral professional tone", 85,
            "No urgent pressure tactics or spammy formatting patterns detected.",
            "No action needed.", "NLP Style Check")

    # P12: Job responsibilities and requirements
    has_resp = any(k in low for k in (
        "responsibilities", "requirements", "skills", "qualification", "b.e.", "b.tech",
        "degree", "experience", "you will", "work with", "duties", "stack",
    ))
    if has_resp:
        add("P12", "Job responsibilities and requirements", "correct", "Responsibilities/skills present", 85,
            "Lists role responsibilities, technical skills, or eligibility criteria.",
            "Review expectations carefully before signing.", "Local NLP")
    else:
        add("P12", "Job responsibilities and requirements", "missing", "Not provided", 50,
            "Specific job responsibilities or eligibility requirements are missing.",
            "Request a detailed job description and day-to-day responsibilities.", "Local NLP")

    # P13: Unusual links and URLs
    if "C1" in fids or "D2" in fids:
        first = fmap.get("C1") or fmap.get("D2")
        add("P13", "Unusual links and URLs", "suspicious", ", ".join(links[:2]) or first["label"], 15,
            first["why"],
            "Do not click shortened links, unknown APK downloads, or login-verification URLs.",
            "Rules C1 / D2")
    elif links:
        add("P13", "Unusual links and URLs", "correct", ", ".join(links[:2]), 85,
            "Links found do not match known WhatsApp/shortener/phishing patterns.",
            "Inspect the full URL before clicking.", "URL Extractor")
    else:
        add("P13", "Unusual links and URLs", "not_applicable", "No URLs in text", 100,
            "No external URLs were present in the text.",
            "No action needed.", "URL Extractor", relevant=False)

    # P14: Missing company registration or identification details (CIN / GSTIN)
    if gst_status in ("bad_format", "bad_checksum"):
        add("P14", "Company registration details (CIN/GSTIN)", "suspicious", gstin, 15,
            ver.get("gstin_note", "GSTIN format or checksum failed."),
            "Do not trust an invalid GSTIN; verify the legal number on gst.gov.in.",
            "Offline GSTIN Checksum")
    elif has_cin or gst_status == "checksum_ok":
        val = f"GSTIN: {gstin}" if gstin else "CIN present"
        add("P14", "Company registration details (CIN/GSTIN)", "correct", val, 85,
            "Registration identifier is present and passes offline format/checksum validation.",
            "Confirm active status on gst.gov.in or mca.gov.in.",
            "Offline GSTIN/CIN Check")
    else:
        add("P14", "Company registration details (CIN/GSTIN)", "missing", "Not provided", 50,
            "Neither CIN nor GSTIN was provided in the offer.",
            "Ask for the company's CIN or GSTIN and verify it on official portals.",
            "Local NLP")

    # P15: Inconsistencies between company, recruiter, and offer letter
    mismatch = False
    mismatch_reason = ""
    if company and free_domains:
        mismatch = True
        mismatch_reason = f"Names '{company}' while communicating via free webmail ({free_domains[0]})."
    elif len(corp_domains) >= 2:
        regs = {extract.registrable_domain(d) for d in corp_domains}
        if len(regs) >= 2:
            mismatch = True
            mismatch_reason = f"Multiple unrelated email domains appear in the same message ({', '.join(sorted(regs))})."

    if mismatch:
        add("P15", "Company-recruiter-letter consistency", "suspicious", "Domain / identity mismatch", 20,
            mismatch_reason,
            "Confirm with the company's official HR desk that the sender is authorized.",
            "Cross-Entity Consistency Check")
    elif company and (corp_domains or has_cin):
        add("P15", "Company-recruiter-letter consistency", "correct", "Consistent identifiers", 85,
            "Company name and corporate contact/registration details align.",
            "No inconsistency detected locally.", "Cross-Entity Consistency Check")
    else:
        add("P15", "Company-recruiter-letter consistency", "unverified", "Insufficient fields to cross-check", 55,
            "Could Not Verify consistency because company domain or registration ID is absent.",
            "Obtain official company email and registration details to cross-check.",
            "Cross-Entity Consistency Check")

    # Additional data-privacy red flags (D1, D3, D4) surfaced in suspicious checklist
    for dfid in ("D1", "D3", "D4"):
        if dfid in fmap:
            f = fmap[dfid]
            add(f"P-{dfid}", f["label"], "suspicious", f["evidence"][:100], 10,
                f["why"],
                "Never share Aadhaar, PAN, bank details, ID selfies, or screen access before verifying the employer.",
                f"Rule {dfid}")

    # Build 3 checklists (Green / Red / Yellow)
    correct_list = [p for p in params if p["relevant"] and p["status"] == "correct"]
    suspicious_list = [p for p in params if p["relevant"] and p["status"] == "suspicious"]
    missing_list = [p for p in params if p["relevant"] and p["status"] in ("missing", "unverified")]

    recommendations = [
        {
            "parameter": p["name"],
            "issue": f"{p['value']} — {p['reason']}",
            "recommendation": p["recommendation"],
        }
        for p in params
        if p["relevant"] and p["status"] in ("suspicious", "missing", "unverified")
    ]

    risk_score = int(result.get("score", 0))
    gen_score = max(0, min(100, 100 - risk_score))

    return {
        "document_type": doc_type,
        "document_type_label": DOC_TYPE_LABELS[doc_type],
        "genuineness_score": gen_score,
        "genuineness_band": genuineness_band(gen_score),
        "entities": {
            "company": company,
            "recruiter_names": recruiters,
            "job_titles": titles,
            "emails": emails,
            "phones": phones,
            "links": links[:8],
            "domain": domain,
            "money": [r for r, _ in money[:8]],
            "joining_dates": joining,
            "durations": durations,
            "locations": locations,
            "gstin": gstin,
            "has_cin": has_cin,
        },
        "parameters": params,
        "checklists": {
            "correct": correct_list,
            "suspicious": suspicious_list,
            "missing": missing_list,
        },
        "recommendations": recommendations,
    }
