"""Optional enrichment entry point. Deterministic CI decisions are computed first."""

import argparse
import json

from .ai.config import Settings
from .ai.service import create_service, fallback
from .read_plan import PlanError, load_plan_document
from .reporting import report_dict
from .risk_engine import analyze_plan


def main(argv=None):
    parser = argparse.ArgumentParser(description="InfraGuard AI optional evidence-backed enrichment.")
    commands = parser.add_subparsers(dest="command", required=True)
    review = commands.add_parser("review")
    review.add_argument("plan_file")
    review.add_argument("--fail-on", choices=("none", "low", "medium", "high", "critical"), default="none")
    index = commands.add_parser("index")
    index.add_argument("--allow-live", action="store_true", help="Explicitly authorize embedding requests after approval.")
    args = parser.parse_args(argv)
    if args.command == "index":
        if not args.allow_live:
            parser.error("Index creation requires explicit --allow-live authorization.")
        try:
            service = create_service(Settings.from_env(), for_index=True)
            try:
                service.build_index()
            finally:
                service.close()
        except Exception:
            print("Index creation unavailable; check configuration and limits.")
            return 1
        print("Curated embedding index created.")
        return 0
    from pathlib import Path
    try:
        assessment = analyze_plan(load_plan_document(Path(args.plan_file)))
    except PlanError:
        print(json.dumps({"error": "invalid_plan"}))
        return 1
    report = report_dict(assessment, args.fail_on)
    rules = sorted({finding.rule_id for finding in assessment.findings})
    try:
        service = create_service(Settings.from_env())
        try:
            enrichment = service.explain(rules)
        finally:
            service.close()
    except Exception:
        enrichment = fallback(rules, "invalid_configuration")
    print(json.dumps({"report": report, "advisory": enrichment}, indent=2))
    return 3 if report["decision"]["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
