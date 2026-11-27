"""Command-line interface for running the model router."""

import argparse
import asyncio
import sys

from router.pipeline import run_pipeline


def main() -> None:
    parser = argparse.ArgumentParser(description="Model Router CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser("run", help="Run the extraction and routing pipeline")
    run_parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Limit number of documents (runs in dry-run mode, writes to reports/dry_run/)",
    )
    run_parser.add_argument(
        "--out",
        type=str,
        default=None,
        help="Custom output file path for output.jsonl",
    )
    run_parser.add_argument(
        "--docs",
        type=str,
        default="data/documents.jsonl",
        help="Path to documents.jsonl",
    )

    args = parser.parse_args()

    if args.command == "run":
        try:
            asyncio.run(
                run_pipeline(
                    limit=args.limit,
                    docs_path=args.docs,
                    out_path=args.out,
                )
            )
        except Exception as exc:
            print(f"Pipeline error: {exc}", file=sys.stderr)
            sys.exit(1)


if __name__ == "__main__":
    main()
