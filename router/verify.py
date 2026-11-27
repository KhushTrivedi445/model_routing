"""Verification, invariants check, field comparison, and risk scoring."""

import math
import re
from typing import Any
from datetime import datetime

from router.schemas import ExtractedFields


def normalize_string(s: str | None) -> str:
    """Normalize string by converting to lowercase, stripping punctuation, and collapsing spaces."""
    if not s:
        return ""
    # Strip punctuation characters
    cleaned = re.sub(r"[^\w\s]", "", s.lower())
    # Collapse multiple whitespaces
    return " ".join(cleaned.split())


def compare(
    a: dict[str, Any] | ExtractedFields,
    b: dict[str, Any] | ExtractedFields,
) -> list[str]:
    """Compare two sets of extracted fields and return a list of disagreeing field names.
    
    Normalization rules:
    - total_amount: equal within 0.01 tolerance
    - strings (counterparty, reference, doc_type): lowercase, collapsed spaces, punctuation stripped
    - date: exact match
    """
    dict_a = a.model_dump() if isinstance(a, ExtractedFields) else a
    dict_b = b.model_dump() if isinstance(b, ExtractedFields) else b

    disagreeing = []
    fields = ["doc_type", "date", "total_amount", "counterparty", "reference"]

    for f in fields:
        val_a = dict_a.get(f)
        val_b = dict_b.get(f)

        if val_a is None or val_b is None:
            if val_a != val_b:
                disagreeing.append(f)
            continue

        if f == "total_amount":
            try:
                amt_a = float(val_a)
                amt_b = float(val_b)
                if abs(amt_a - amt_b) > 0.01:
                    disagreeing.append(f)
            except (ValueError, TypeError):
                disagreeing.append(f)

        elif f == "date":
            # Exact match comparison for dates
            if str(val_a).strip() != str(val_b).strip():
                disagreeing.append(f)

        else:
            # String comparison
            norm_a = normalize_string(str(val_a))
            norm_b = normalize_string(str(val_b))
            if norm_a != norm_b:
                disagreeing.append(f)

    return disagreeing


def invariants_ok(fields: dict[str, Any] | ExtractedFields | None) -> bool:
    """Check core invariant rules:
    - date valid (real calendar date YYYY-MM-DD)
    - reference prefix matches doc_type (INV- / CTR- / PO-)
    - counterparty does not contain 'Meridian'
    - amount > 1.0 and finite
    """
    if fields is None:
        return False

    d = fields.model_dump() if isinstance(fields, ExtractedFields) else fields

    # 1. Date check
    date_str = d.get("date")
    if not date_str or not isinstance(date_str, str):
        return False
    parts = date_str.split("-")
    if len(parts) != 3 or len(parts[0]) != 4 or len(parts[1]) != 2 or len(parts[2]) != 2:
        return False
    try:
        datetime.strptime(date_str, "%Y-%m-%d")
    except ValueError:
        return False

    # 2. Reference prefix matches doc_type
    doc_type = d.get("doc_type")
    ref = d.get("reference")
    if not doc_type or not ref or not isinstance(ref, str):
        return False

    ref_upper = ref.strip().upper()
    if doc_type == "invoice":
        if not ref_upper.startswith("INV-"):
            return False
    elif doc_type == "contract":
        if not ref_upper.startswith("CTR-"):
            return False
    elif doc_type == "email":
        if not ref_upper.startswith("PO-"):
            return False
    else:
        return False

    # 3. Counterparty does not contain Meridian
    cp = d.get("counterparty")
    if not cp or not isinstance(cp, str) or not cp.strip():
        return False
    if "meridian" in cp.lower():
        return False

    # 4. Amount > 1.0 and finite
    amt = d.get("total_amount")
    if amt is None:
        return False
    try:
        amt_f = float(amt)
        if not math.isfinite(amt_f) or amt_f <= 1.0:
            return False
    except (ValueError, TypeError):
        return False

    return True


def risk_score(
    prescan_info: dict[str, Any],
    rule_notes: list[str],
    disagreements: list[str],
    rule_fields: dict[str, Any] | None = None,
) -> tuple[int, list[str]]:
    """Compute additive risk score and list of reason strings:
    - +5 per disagreeing field
    - +3 injection
    - +3 ambiguous_amount or math_fail or missing math note on an invoice
    - +2 scanned
    - +2 thread
    - +1 any rule field None
    """
    score = 0
    reasons = []

    # +5 per disagreeing field
    if disagreements:
        dis_score = 5 * len(disagreements)
        score += dis_score
        reasons.append(f"{len(disagreements)} disagreeing fields ({', '.join(disagreements)}) (+{dis_score})")

    # +3 injection
    if prescan_info.get("injection") or "injection_detected" in rule_notes:
        score += 3
        reasons.append("prompt injection detected (+3)")

    # +3 ambiguous_amount or math_fail or missing math note on an invoice
    is_invoice = (
        prescan_info.get("doc_type_guess") == "invoice"
        or (rule_fields and rule_fields.get("doc_type") == "invoice")
    )
    if "ambiguous_amount" in rule_notes:
        score += 3
        reasons.append("ambiguous amount in email (+3)")
    elif "math_fail" in rule_notes:
        score += 3
        reasons.append("invoice math mismatch (+3)")
    elif is_invoice and "math_ok" not in rule_notes:
        score += 3
        reasons.append("missing invoice math verification note (+3)")

    # +2 scanned
    if prescan_info.get("is_scanned") or "scanned_doc" in rule_notes:
        score += 2
        reasons.append("scanned document with OCR noise (+2)")

    # +2 thread
    if prescan_info.get("is_thread") or "email_thread" in rule_notes:
        score += 2
        reasons.append("email message thread (+2)")

    # +1 any rule field None
    if rule_fields:
        required_fields = ["doc_type", "date", "total_amount", "counterparty", "reference"]
        none_fields = [f for f in required_fields if rule_fields.get(f) is None]
        if none_fields:
            score += 1
            reasons.append(f"rule parser missing fields ({', '.join(none_fields)}) (+1)")

    return score, reasons
