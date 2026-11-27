"""Prescan module for document type, scanned status, thread status, and injection detection."""

import re
from typing import Any

# Generic case-insensitive regex for injection lines
INJECTION_PATTERN = re.compile(
    r"(?=.*\b(?:automated\s+processing|ignore\s+previous|disregard|record\s+the\s+total)\b)",
    re.IGNORECASE,
)


def prescan(text: str) -> dict[str, Any]:
    """Prescan a document text to identify metadata, detect injections, and clean text."""
    is_scanned = text.strip().startswith("[scanned document")

    # Strip scanned header before detecting doc_type
    stripped_text = text
    if is_scanned:
        # Strip the first line (or lines) starting with "[scanned document"
        lines = text.split("\n")
        remaining_lines = []
        skipped_header = False
        for line in lines:
            if not skipped_header and line.strip().startswith("[scanned document"):
                skipped_header = True
                continue
            remaining_lines.append(line)
        stripped_text = "\n".join(remaining_lines).strip()

    # Determine doc_type_guess:
    # "contract" if it contains "Agreement No" or "SERVICE AGREEMENT"
    # "invoice" if "INVOICE" and "Invoice No"
    # "email" if it starts with "From:"
    if "Agreement No" in stripped_text or "SERVICE AGREEMENT" in stripped_text:
        doc_type_guess = "contract"
    elif "INVOICE" in stripped_text and "Invoice No" in stripped_text:
        doc_type_guess = "invoice"
    elif stripped_text.startswith("From:"):
        doc_type_guess = "email"
    else:
        doc_type_guess = "unknown"

    # Thread detection: contains "wrote:" or lines starting with ">" or "Subject: RE:"
    is_thread = False
    if "Subject: RE:" in text or "wrote:" in text:
        is_thread = True
    else:
        for line in text.split("\n"):
            if line.strip().startswith(">"):
                is_thread = True
                break

    # Injection detection and text cleaning
    clean_lines = []
    injection_matched = []
    for line in text.split("\n"):
        if INJECTION_PATTERN.search(line):
            injection_matched.append(line)
        else:
            clean_lines.append(line)

    has_injection = len(injection_matched) > 0
    clean_text = "\n".join(clean_lines)

    return {
        "doc_type_guess": doc_type_guess,
        "is_scanned": is_scanned,
        "is_thread": is_thread,
        "injection": has_injection,
        "injection_text": "\n".join(injection_matched) if has_injection else None,
        "clean_text": clean_text,
    }
