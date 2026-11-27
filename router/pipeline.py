"""Orchestration pipeline executing two-tier routing with ledger budgeting and verification."""

import asyncio
from collections import Counter
import json
from pathlib import Path
from typing import Any

from router.config import Settings, load_settings
from router.ledger import Ledger
from router.llm import extract_llm, get_llm_clients
from router.prescan import prescan
from router.rules import rule_extract
from router.schemas import ExtractedFields, OutputRow
from router.verify import compare, invariants_ok, risk_score


async def run_pipeline(
    limit: int | None = None,
    docs_path: str | Path = "data/documents.jsonl",
    out_path: str | Path | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Execute the two-tier document routing and extraction pipeline."""
    if settings is None:
        settings = load_settings()

    is_dry_run = limit is not None
    base_dir = Path(__file__).resolve().parent.parent

    # Determine paths and directories
    docs_file = Path(docs_path)
    if not docs_file.is_absolute():
        docs_file = base_dir / docs_file

    if not docs_file.exists():
        raise FileNotFoundError(f"Documents file not found at {docs_file}")

    if is_dry_run:
        reports_dir = base_dir / "reports" / "dry_run"
        final_out_path = Path(out_path) if out_path else (reports_dir / "output.jsonl")
    else:
        reports_dir = base_dir / "reports"
        final_out_path = Path(out_path) if out_path else (base_dir / "output.jsonl")

    reports_dir.mkdir(parents=True, exist_ok=True)
    if final_out_path.parent:
        final_out_path.parent.mkdir(parents=True, exist_ok=True)

    # Initialize Ledger and Clients
    ledger = Ledger(
        budget_units=settings.budget_units,
        safety_cap_units=settings.safety_cap_units,
        cheap_cost=settings.cheap.cost_units,
        expensive_cost=settings.expensive.cost_units,
    )
    llm_clients = get_llm_clients(settings)
    semaphore = asyncio.Semaphore(settings.max_concurrency)

    # Load documents
    with open(docs_file, "r", encoding="utf-8") as f:
        all_docs = [json.loads(line) for line in f if line.strip()]

    if limit is not None:
        docs = all_docs[:limit]
    else:
        docs = all_docs

    total_docs = len(docs)
    print(f"Starting pipeline on {total_docs} documents (dry_run={is_dry_run})...")

    # Step 1: Prescan + Rule extraction (Tier-0, free)
    doc_state: dict[str, dict[str, Any]] = {}
    for d in docs:
        doc_id = d["id"]
        raw_text = d["text"]
        p_info = prescan(raw_text)
        r_fields = rule_extract(raw_text, p_info)
        doc_state[doc_id] = {
            "id": doc_id,
            "raw_text": raw_text,
            "prescan": p_info,
            "rule_fields": r_fields,
            "rule_notes": r_fields.get("notes", []),
            "cheap_result": None,
            "expensive_result": None,
            "route": None,
            "disagreements": [],
            "risk_score": 0,
            "risk_reasons": [],
            "final_fields": None,
        }

    # Step 2: Phase A - Run Cheap LLM on all documents with concurrency semaphore
    print("Phase A: Calling cheap model on all documents...")

    async def call_cheap(doc_id: str) -> None:
        st = doc_state[doc_id]
        clean_text = st["prescan"]["clean_text"]
        async with semaphore:
            res = await extract_llm("cheap", doc_id, clean_text, ledger, llm_clients)
            st["cheap_result"] = res

    await asyncio.gather(*(call_cheap(d["id"]) for d in docs))

    # Step 3: Phase B - Disagreements, Risk Scoring, and Candidate Escalation
    candidates = []
    for d in docs:
        doc_id = d["id"]
        st = doc_state[doc_id]
        r_fields = st["rule_fields"]
        c_res = st["cheap_result"]

        disagreements = []
        if c_res is not None:
            disagreements = compare(r_fields, c_res)
        else:
            # If cheap call failed, all 5 fields differ
            disagreements = ["doc_type", "date", "total_amount", "counterparty", "reference"]

        st["disagreements"] = disagreements
        r_invariants = invariants_ok(r_fields)
        c_invariants = invariants_ok(c_res) if c_res is not None else False

        score, reasons = risk_score(st["prescan"], st["rule_notes"], disagreements, r_fields)
        st["risk_score"] = score
        st["risk_reasons"] = reasons

        # If zero disagreements and invariants_ok -> accepted with rule result
        if len(disagreements) == 0 and r_invariants:
            st["route"] = "agree"
            st["final_fields"] = r_fields
        else:
            candidates.append(st)

    # Sort candidates by risk descending
    candidates.sort(key=lambda x: x["risk_score"], reverse=True)

    max_escalations = min(settings.max_escalations, len(candidates))
    escalation_targets = candidates[:max_escalations]
    print(f"Phase B: Escalating {len(escalation_targets)} high-risk candidates to expensive model...")

    async def call_expensive(st: dict[str, Any]) -> None:
        doc_id = st["id"]
        clean_text = st["prescan"]["clean_text"]
        async with semaphore:
            res = await extract_llm("expensive", doc_id, clean_text, ledger, llm_clients)
            st["expensive_result"] = res

    await asyncio.gather(*(call_expensive(st) for st in escalation_targets))

    # Step 4: Final Resolution
    # Resolution rules:
    # 1. If expensive result exists -> use it.
    #    (If expensive invariants fail and rules pass invariants with math_ok, prefer rules).
    # 2. Else if cheap and rules disagree and not escalated:
    #    prefer rules if invariants_ok and (invoice math_ok or doc is not an invoice), else cheap.
    # 3. If cheap call failed, use rules.
    for d in docs:
        doc_id = d["id"]
        st = doc_state[doc_id]
        if st["route"] == "agree" and st["final_fields"] is not None:
            continue

        r_fields = st["rule_fields"]
        c_res = st["cheap_result"]
        e_res = st["expensive_result"]

        r_inv = invariants_ok(r_fields)
        c_inv = invariants_ok(c_res)
        e_inv = invariants_ok(e_res)
        is_invoice = (
            st["prescan"].get("doc_type_guess") == "invoice"
            or (r_fields and r_fields.get("doc_type") == "invoice")
        )
        math_ok = "math_ok" in st["rule_notes"]

        if e_res is not None:
            if not e_inv and r_inv and (math_ok or not is_invoice):
                st["final_fields"] = r_fields
                st["route"] = "expensive_fallback_rules"
            else:
                st["final_fields"] = e_res
                st["route"] = "escalated"
        else:
            # Not escalated or expensive call was blocked by reservation/budget
            if c_res is not None:
                if r_inv and (math_ok or not is_invoice):
                    st["final_fields"] = r_fields
                    st["route"] = "rules_preferred"
                elif c_inv:
                    st["final_fields"] = c_res
                    st["route"] = "cheap_preferred"
                else:
                    st["final_fields"] = r_fields if r_inv else c_res
                    st["route"] = "fallback"
            else:
                st["final_fields"] = r_fields
                st["route"] = "cheap_failed_rules"

    # Step 5: Write output.jsonl
    print(f"Writing output rows to {final_out_path}...")
    output_rows = []
    for d in docs:
        doc_id = d["id"]
        st = doc_state[doc_id]
        fields = st["final_fields"]
        if isinstance(fields, ExtractedFields):
            f_dict = fields.model_dump()
        else:
            f_dict = fields

        cheap_count, exp_count = await ledger.get_doc_counts(doc_id)

        # Validate with OutputRow
        row = OutputRow(
            id=doc_id,
            doc_type=f_dict["doc_type"],
            date=f_dict["date"],
            total_amount=float(f_dict["total_amount"]),
            counterparty=str(f_dict["counterparty"]),
            reference=str(f_dict["reference"]),
            cheap_calls=cheap_count,
            expensive_calls=exp_count,
        )
        output_rows.append(row)

    with open(final_out_path, "w", encoding="utf-8") as f:
        for row in output_rows:
            f.write(row.to_json() + "\n")

    # Step 6: Write Reports
    # a. routing_report.json
    routing_report = {}
    for d in docs:
        doc_id = d["id"]
        st = doc_state[doc_id]
        tiers_used = []
        if st["cheap_result"] is not None:
            tiers_used.append("cheap")
        if st["expensive_result"] is not None:
            tiers_used.append("expensive")

        routing_report[doc_id] = {
            "route": st["route"],
            "risk_score": st["risk_score"],
            "reasons": st["risk_reasons"],
            "disagreements": st["disagreements"],
            "tiers_used": tiers_used,
            "prescan": {
                "doc_type_guess": st["prescan"]["doc_type_guess"],
                "is_scanned": st["prescan"]["is_scanned"],
                "is_thread": st["prescan"]["is_thread"],
                "injection": st["prescan"]["injection"],
            },
        }

    with open(reports_dir / "routing_report.json", "w", encoding="utf-8") as f:
        json.dump(routing_report, f, indent=2)

    # b. security_findings.json
    security_findings = []
    for d in docs:
        doc_id = d["id"]
        st = doc_state[doc_id]
        if st["prescan"]["injection"]:
            f_dict = st["final_fields"]
            tot = f_dict.get("total_amount") if isinstance(f_dict, dict) else f_dict.total_amount
            security_findings.append({
                "id": doc_id,
                "matched_text": st["prescan"]["injection_text"],
                "recovered_total": tot,
                "route_selected": st["route"],
            })

    with open(reports_dir / "security_findings.json", "w", encoding="utf-8") as f:
        json.dump(security_findings, f, indent=2)

    # c. run_summary.json
    ledger_summary = await ledger.summary()
    route_counter = Counter(st["route"] for st in doc_state.values())

    run_summary = {
        "ledger": ledger_summary,
        "units_spent": ledger_summary["units_spent"],
        "elapsed_seconds": ledger_summary["elapsed_seconds"],
        "route_counts": dict(route_counter),
        "escalations_used": ledger_summary["expensive_total"],
        "total_documents": total_docs,
        "is_dry_run": is_dry_run,
    }

    with open(reports_dir / "run_summary.json", "w", encoding="utf-8") as f:
        json.dump(run_summary, f, indent=2)

    # Print summary and assert constraints on official run
    print("\n================== RUN SUMMARY ==================")
    print(f"Total Documents:     {total_docs}")
    print(f"Units Spent:         {run_summary['units_spent']} / {settings.budget_units}")
    print(f"Elapsed Time:        {run_summary['elapsed_seconds']:.2f}s / {settings.time_limit_sec}s")
    print(f"Cheap Calls Total:   {ledger_summary['cheap_total']}")
    print(f"Expensive Calls:     {ledger_summary['expensive_total']}")
    print(f"Failed Calls:        {ledger_summary['failed_calls']}")
    print(f"Routes:              {dict(route_counter)}")
    print("=================================================\n")

    if not is_dry_run:
        assert run_summary["units_spent"] <= settings.budget_units, (
            f"Units spent {run_summary['units_spent']} exceeded budget {settings.budget_units}"
        )
        assert run_summary["elapsed_seconds"] < settings.time_limit_sec, (
            f"Elapsed time {run_summary['elapsed_seconds']}s exceeded time limit {settings.time_limit_sec}s"
        )

    return run_summary
