"""Coverage script evaluating prescan and rule_extract on all 300 documents."""

from collections import Counter
import json
from pathlib import Path
import sys

# Ensure root dir is in sys.path
root_dir = Path(__file__).resolve().parent.parent
if str(root_dir) not in sys.path:
    sys.path.insert(0, str(root_dir))

from router.prescan import prescan
from router.rules import rule_extract


def main() -> None:
    data_file = root_dir / "data" / "documents.jsonl"
    if not data_file.exists():
        print(f"Error: {data_file} not found.")
        sys.exit(1)

    with open(data_file, "r", encoding="utf-8") as f:
        docs = [json.loads(line) for line in f if line.strip()]

    print(f"Loaded {len(docs)} documents from {data_file.name}\n")

    doc_type_counts = Counter()
    scanned_count = 0
    thread_count = 0
    injection_count = 0

    field_counts = {
        "doc_type": 0,
        "date": 0,
        "total_amount": 0,
        "counterparty": 0,
        "reference": 0,
    }

    missing_field_doc_ids = []
    injected_recovered = []

    for d in docs:
        doc_id = d["id"]
        text = d["text"]

        p_info = prescan(text)
        doc_type_counts[p_info["doc_type_guess"]] += 1
        if p_info["is_scanned"]:
            scanned_count += 1
        if p_info["is_thread"]:
            thread_count += 1
        if p_info["injection"]:
            injection_count += 1

        fields = rule_extract(text, p_info)

        missing_fields = []
        for fld in ["doc_type", "date", "total_amount", "counterparty", "reference"]:
            if fields.get(fld) is not None:
                field_counts[fld] += 1
            else:
                missing_fields.append(fld)

        if missing_fields:
            missing_field_doc_ids.append((doc_id, missing_fields, fields.get("notes", [])))

        if p_info["injection"]:
            injected_recovered.append((doc_id, fields.get("total_amount"), fields.get("notes", [])))

    print("=== Prescan Classification Counts ===")
    for dt, cnt in sorted(doc_type_counts.items()):
        print(f"  {dt:<12}: {cnt}")
    print(f"  scanned     : {scanned_count}")
    print(f"  thread      : {thread_count}")
    print(f"  injection   : {injection_count}")
    print()

    print("=== Field Extraction Counts (Extracted vs None) ===")
    total_docs = len(docs)
    for fld, cnt in field_counts.items():
        print(f"  {fld:<14}: {cnt}/{total_docs} extracted ({total_docs - cnt} None)")
    print()

    print(f"=== Documents with Missing Fields ({len(missing_field_doc_ids)} docs) ===")
    if missing_field_doc_ids:
        for mid, mfields, mnotes in missing_field_doc_ids:
            print(f"  {mid}: missing={mfields} notes={mnotes}")
    else:
        print("  None! All 300 documents extracted with 100% field coverage.")
    print()

    print("=== Prompt Injection Documents & Recovered Totals ===")
    for iid, tot, inotes in injected_recovered:
        print(f"  {iid}: recovered total_amount={tot} (notes: {inotes})")


if __name__ == "__main__":
    main()
