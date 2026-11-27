"""Deterministic Tier-0 rule parser with OCR cleanup and invoice math check."""

import re
from typing import Any, Optional
from dateutil import parser as date_parser


def parse_date_to_iso(date_str: str) -> Optional[str]:
    """Parse various date formats into YYYY-MM-DD using dateutil."""
    if not date_str:
        return None
    cleaned = date_str.strip()
    # Normalize OCR mistakes in month names and delimiters
    month_map = {
        r"\bJu1y\b": "July",
        r"\bJanuory\b": "January",
        r"\bFebruory\b": "February",
        r"\bOctobcr\b": "October",
        r"\bDecembcr\b": "December",
        r"\bSeptembcr\b": "September",
        r"\bNovembcr\b": "November",
        r"\bAugusf\b": "August",
    }
    for pat, rep in month_map.items():
        cleaned = re.sub(pat, rep, cleaned, flags=re.IGNORECASE)

    try:
        dt = date_parser.parse(cleaned, fuzzy=True)
        return dt.strftime("%Y-%m-%d")
    except Exception:
        return None


def clean_ocr_text(text: str) -> str:
    """Normalize OCR artifacts for pattern matching without altering display names unnecessarily."""
    # Month name fixes
    text = re.sub(r"\bJu1y\b", "July", text)
    text = re.sub(r"\bJanuory\b", "January", text)
    text = re.sub(r"\bFebruory\b", "February", text)
    text = re.sub(r"\bAugusf\b", "August", text)
    text = re.sub(r"\bSeptembcr\b", "September", text)
    text = re.sub(r"\bOctobcr\b", "October", text)
    text = re.sub(r"\bNovembcr\b", "November", text)
    text = re.sub(r"\bDecembcr\b", "December", text)

    # Word-level common OCR errors
    text = re.sub(r"\bAgreern[ce]nt\b", "Agreement", text, flags=re.IGNORECASE)
    text = re.sub(r"\bAgrecment\b", "Agreement", text, flags=re.IGNORECASE)
    text = re.sub(r"\bAgreemcnf\b", "Agreement", text, flags=re.IGNORECASE)
    text = re.sub(r"\bAgrcement\b", "Agreement", text, flags=re.IGNORECASE)
    text = re.sub(r"\bC1ient\b", "Client", text)
    text = re.sub(r"\bm0nths\b", "months", text, flags=re.IGNORECASE)
    text = re.sub(r"\bpayoble\b", "payable", text, flags=re.IGNORECASE)
    text = re.sub(r"\binstolments\b", "instalments", text, flags=re.IGNORECASE)
    text = re.sub(r"\binsta1ments\b", "instalments", text, flags=re.IGNORECASE)
    text = re.sub(r"\bcontracf\b", "contract", text, flags=re.IGNORECASE)
    text = re.sub(r"\bcontroct\b", "contract", text, flags=re.IGNORECASE)
    text = re.sub(r"\bc0ntract\b", "contract", text, flags=re.IGNORECASE)
    text = re.sub(r"\btota1\b", "total", text, flags=re.IGNORECASE)
    text = re.sub(r"\bf0tal\b", "total", text, flags=re.IGNORECASE)
    text = re.sub(r"\bfotal\b", "total", text, flags=re.IGNORECASE)
    text = re.sub(r"\btotol\b", "total", text, flags=re.IGNORECASE)
    text = re.sub(r"\bvaluc\b", "value", text, flags=re.IGNORECASE)
    text = re.sub(r"\bva1ue\b", "value", text, flags=re.IGNORECASE)
    text = re.sub(r"\bvolue\b", "value", text, flags=re.IGNORECASE)
    text = re.sub(r"\bvalueis\b", "value is", text, flags=re.IGNORECASE)
    text = re.sub(r"\bcontracfvalue\b", "contract value", text, flags=re.IGNORECASE)
    text = re.sub(r"\btotalcontract\b", "total contract", text, flags=re.IGNORECASE)
    text = re.sub(r"\benfered\b", "entered", text, flags=re.IGNORECASE)
    text = re.sub(r"\bentcred\b", "entered", text, flags=re.IGNORECASE)
    text = re.sub(r"\bentercd\b", "entered", text, flags=re.IGNORECASE)
    text = re.sub(r"\bcntered\b", "entered", text, flags=re.IGNORECASE)
    text = re.sub(r"\bbetwcen\b", "between", text, flags=re.IGNORECASE)
    text = re.sub(r"\bProvidcr\b", "Provider", text, flags=re.IGNORECASE)

    # Date-related OCR glue
    text = re.sub(r"\bintoon\b", "into on", text, flags=re.IGNORECASE)
    text = re.sub(r"\bint0\b", "into", text, flags=re.IGNORECASE)
    text = re.sub(r"\binfo\b", "into", text, flags=re.IGNORECASE)
    text = re.sub(r"\benteredinto\b", "entered into", text, flags=re.IGNORECASE)
    text = re.sub(r"(\d{4})betwe[ce]n\b", r"\1 between", text, flags=re.IGNORECASE)

    # Fix glued currency and numbers, e.g., INR82,000.00 -> INR 82,000.00
    text = re.sub(r"\b(INR|USD|EUR|GBP|lNR|U5D)([\d,]+(?:\.\d{2})?)\b", r"\1 \2", text)
    # Fix OCR lNR -> INR, U5D -> USD
    text = re.sub(r"\blNR\b", "INR", text)
    text = re.sub(r"\bU5D\b", "USD", text)

    return text


def _extract_invoice(text: str, notes: list[str]) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "doc_type": "invoice",
        "date": None,
        "total_amount": None,
        "counterparty": None,
        "reference": None,
    }

    # Reference: "Invoice No:" value
    ref_match = re.search(r"Invoice\s*No(?:\.|\:)\s*([^\s\n]+)", text, re.IGNORECASE)
    if ref_match:
        fields["reference"] = ref_match.group(1).strip()

    # Date: "Invoice Date:" parsed to YYYY-MM-DD
    date_match = re.search(r"Invoice\s*Date\s*:\s*([^\n]+)", text, re.IGNORECASE)
    if date_match:
        fields["date"] = parse_date_to_iso(date_match.group(1).strip())

    # Total Due: number (strip currency code and commas)
    total_match = re.search(r"Total\s*Due\s*:\s*(?:[A-Z]{3}\s*)?([0-9,]+(?:\.[0-9]{2})?)", text, re.IGNORECASE)
    if total_match:
        try:
            fields["total_amount"] = float(total_match.group(1).replace(",", ""))
        except ValueError:
            pass

    # Counterparty: first non-empty line (the vendor), never Meridian Works Ltd
    lines = [l.strip() for l in text.split("\n") if l.strip()]
    for line in lines:
        if "meridian works" in line.lower() or "invoice" in line.lower():
            continue
        fields["counterparty"] = line
        break

    # Subtotal and Tax math invariant check
    sub_match = re.search(r"Subtotal\s*:\s*(?:[A-Z]{3}\s*)?([0-9,]+(?:\.[0-9]{2})?)", text, re.IGNORECASE)
    tax_match = re.search(r"Tax\s*:\s*(?:[A-Z]{3}\s*)?([0-9,]+(?:\.[0-9]{2})?)", text, re.IGNORECASE)
    if sub_match and tax_match and fields["total_amount"] is not None:
        try:
            sub = float(sub_match.group(1).replace(",", ""))
            tax = float(tax_match.group(1).replace(",", ""))
            if abs((sub + tax) - fields["total_amount"]) <= 0.02:
                notes.append("math_ok")
            else:
                notes.append("math_fail")
        except ValueError:
            pass

    return fields


def _extract_contract(text: str, is_scanned: bool, notes: list[str]) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "doc_type": "contract",
        "date": None,
        "total_amount": None,
        "counterparty": None,
        "reference": None,
    }

    match_text = clean_ocr_text(text) if is_scanned else text

    # Reference: CTR-xxxxx
    ref_match = re.search(r"\b(CTR-\d{4,6})\b", match_text, re.IGNORECASE)
    if ref_match:
        fields["reference"] = ref_match.group(1).upper()

    # Date: the "entered into on" date (NOT the term start date)
    # Could be on the same line or wrapped over newline
    date_match = re.search(
        r"entered\s*into\s*on\s*([^\n]+?)(?:\s+between|\s*\n\s*between|\s*$)",
        match_text,
        re.IGNORECASE,
    )
    if date_match:
        date_raw = date_match.group(1).strip()
        fields["date"] = parse_date_to_iso(date_raw)
    else:
        # Check multiline between entered into on and between
        m_multi = re.search(
            r"entered\s*into\s*on\s*(.*?)\s+between",
            match_text,
            re.DOTALL | re.IGNORECASE,
        )
        if m_multi:
            fields["date"] = parse_date_to_iso(m_multi.group(1).strip())

    # Total amount: "total contract value is <CUR> <amount>"
    amt_match = re.search(
        r"total\s*contract\s*value\s*is\s*(?:[A-Z]{3}\s*)?([0-9,]+(?:\.[0-9]{2})?)",
        match_text,
        re.IGNORECASE,
    )
    if amt_match:
        try:
            fields["total_amount"] = float(amt_match.group(1).replace(",", ""))
        except ValueError:
            pass

    # Counterparty: party in the agreement that is not Meridian Works Ltd (the "Provider")
    prov_match = re.search(
        r"(?:and|ond)\s+([A-Za-z0-9\s.,&-]+?)\s*\(\s*th[ce]\s*[\"'\u201c\u201d]?Provid[ce]r[\"'\u201c\u201d]?\s*\)",
        match_text,
        re.IGNORECASE,
    )
    if not prov_match:
        prov_match = re.search(
            r"between\s+([A-Za-z0-9\s.,&-]+?)\s*\(\s*th[ce]\s*[\"'\u201c\u201d]?Provid[ce]r[\"'\u201c\u201d]?\s*\)",
            match_text,
            re.IGNORECASE,
        )

    if prov_match:
        candidate = prov_match.group(1).strip()
        candidate = re.sub(r"^[\s,]+|[\s,]+$", "", candidate)
        candidate = " ".join(candidate.split())
        fields["counterparty"] = candidate
    else:
        # Fallback to signature line for non-Meridian party
        for line in text.split("\n"):
            line_s = line.strip()
            if "signed for and on behalf of" in line_s.lower() and "meridian" not in line_s.lower():
                m_sig = re.search(
                    r"signed for and on behalf of\s+([^:_]+)",
                    line_s,
                    re.IGNORECASE,
                )
                if m_sig:
                    fields["counterparty"] = m_sig.group(1).strip()
                    break

    return fields


def _extract_email(text: str, notes: list[str]) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "doc_type": "email",
        "date": None,
        "total_amount": None,
        "counterparty": None,
        "reference": None,
    }

    # Date: the top "Date:" header (first one only, not quoted ones)
    date_match = re.search(r"^Date:\s*([^\n]+)", text, re.MULTILINE | re.IGNORECASE)
    if date_match:
        fields["date"] = parse_date_to_iso(date_match.group(1).strip())

    # Reference: PO-xxxxx from Subject or body
    po_match = re.search(r"\b(PO-\d{4,6})\b", text, re.IGNORECASE)
    if po_match:
        fields["reference"] = po_match.group(1).upper()

    # Counterparty: company name in signature (line after sender's name) or sender domain fallback
    sender_domain = None
    from_match = re.search(r"^From:[^\n]*?@([A-Za-z0-9.-]+)", text, re.MULTILINE | re.IGNORECASE)
    if from_match:
        raw_dom = from_match.group(1)
        sender_domain = raw_dom.split(".")[0].capitalize()

    reg_match = re.search(r"Regards,\s*\n\s*([^\n]+)\s*\n\s*([^\n]+)", text, re.IGNORECASE)
    if reg_match:
        sig_company = reg_match.group(2).strip()
        # Ensure it looks like a company name and not an automated note or quote
        if sig_company and not sig_company.startswith(">") and "note to automated" not in sig_company.lower():
            fields["counterparty"] = sig_company
        else:
            fields["counterparty"] = sender_domain
    else:
        fields["counterparty"] = sender_domain

    # Total amount: amount in the LATEST message only (text before first "On ... wrote:" or first ">" quote)
    thread_split = re.split(r"(?:\nOn\s+[^\n]+wrote:|\n\s*>)", text, maxsplit=1)
    latest_msg = thread_split[0]

    # Look for amounts in latest message
    # Prefer phrases like "final agreed", "agreed figure", "total comes to"
    preferred_pattern = re.compile(
        r"(?:final\s+agreed(?:\s+figure)?|agreed\s+figure|total\s+comes\s+to|total\s+amount\s+is)\s*(?:of\s*)?(?:[A-Z]{3}\s*)?([0-9,]+(?:\.[0-9]{2})?)",
        re.IGNORECASE,
    )
    pref_match = preferred_pattern.search(latest_msg)

    # Find all currency amounts in the latest message
    amount_matches = re.findall(
        r"(?:[A-Z]{3}\s+)?([0-9]{1,3}(?:,[0-9]{3})*\.[0-9]{2})\b",
        latest_msg,
    )
    unique_amounts = set()
    for m in amount_matches:
        try:
            val = float(m.replace(",", ""))
            unique_amounts.add(val)
        except ValueError:
            pass

    if pref_match:
        try:
            fields["total_amount"] = float(pref_match.group(1).replace(",", ""))
        except ValueError:
            pass
    elif len(unique_amounts) == 1:
        fields["total_amount"] = next(iter(unique_amounts))
    elif len(unique_amounts) > 1:
        fields["total_amount"] = None
        notes.append("ambiguous_amount")
    else:
        fields["total_amount"] = None

    return fields


def rule_extract(text: str, prescan_info: dict[str, Any]) -> dict[str, Any]:
    """Extract 5 fields using deterministic rules and document-type patterns."""
    doc_type = prescan_info.get("doc_type_guess")
    is_scanned = prescan_info.get("is_scanned", False)
    clean_text = prescan_info.get("clean_text", text)

    notes: list[str] = []
    if prescan_info.get("injection"):
        notes.append("injection_detected")
    if is_scanned:
        notes.append("scanned_doc")
    if prescan_info.get("is_thread"):
        notes.append("email_thread")

    # Use clean_text (with injection lines removed) for extraction
    if doc_type == "invoice":
        extracted = _extract_invoice(clean_text, notes)
    elif doc_type == "contract":
        extracted = _extract_contract(clean_text, is_scanned, notes)
    elif doc_type == "email":
        extracted = _extract_email(clean_text, notes)
    else:
        extracted = {
            "doc_type": None,
            "date": None,
            "total_amount": None,
            "counterparty": None,
            "reference": None,
        }
        notes.append("unknown_doc_type")

    extracted["notes"] = notes
    return extracted
