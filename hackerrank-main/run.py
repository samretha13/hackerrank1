"""AdPilot AI unified CLI entrypoint for dataset inspection, batch processing, evaluation, server, and packaging."""

from __future__ import annotations

import argparse
import os
import sys
import zipfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def cmd_status() -> int:
    from app.main import container

    status = container.ingestion.get_status()
    print(f"Dataset Dir: {status['dataset_dir']}")
    print(f"Dataset Ready: {status['dataset_ready']}")
    print(
        f"Present Artifacts: {status['present_artifacts']}/{status['total_expected_artifacts']}"
    )
    print(f"Scored Requests: {status['scored_requests_count']}")
    print(f"Sample Requests: {status['sample_requests_count']}")
    for item in status["artifacts"]:
        mark = "[OK]" if item["present"] else "[MISSING]"
        print(f"  {mark} {item['name']} ({item['kind']}) - {item['role']}")
    return 0


def cmd_process(source: str, limit: int | None, run_ai_eval: bool) -> int:
    from app.database.repositories import pick_field
    from app.main import container

    status = container.ingestion.get_status()
    requests = container.repo.get_requests(source)
    if not requests:
        print(
            f"BLOCKED: No requests found for source='{source}' in {status['dataset_dir']}."
        )
        # Ensure honest blocked evaluation & empty-header output exist without inventing data
        container.reports.write_output_csv([], expected_case_ids=[])
        container.reports.write_evaluation_artifacts(
            results=[],
            total_cases=0,
            dataset_ready=False,
            status_message=(
                f"BLOCKED: Official dataset files not yet supplied in {status['dataset_dir']}."
            ),
        )
        container.reports.write_usage_report()
        return 1

    target_rows = requests[:limit] if limit else requests
    provider, model_name = container.llm.get_active_info()
    container.audit.usage.reset_for_run(provider, model_name, run_source=source)

    plans = []
    eval_results = []
    expected_ids = []

    for idx, row in enumerate(target_rows, start=1):
        cid = str(pick_field(row, "case_id", "request_id", "id"))
        expected_ids.append(cid)
        plan = container.orchestrator.analyze_case(
            cid, source=source, run_ai_evaluator=run_ai_eval
        )
        plans.append(plan)
        if plan.evaluation:
            eval_results.append(plan.evaluation)
        container.audit.usage.requests_processed += 1
        if idx % 25 == 0 or idx == len(target_rows):
            print(f"Processed {idx}/{len(target_rows)} requests...")

    out_info = container.reports.write_output_csv(plans, expected_case_ids=expected_ids)
    eval_summary = container.reports.write_evaluation_artifacts(
        results=eval_results,
        total_cases=len(target_rows),
        dataset_ready=status["dataset_ready"],
        status_message=f"Completed full pipeline run across {len(plans)} cases from {source}.",
    )
    container.audit.save_audit_log()
    usage_info = container.reports.write_usage_report()

    print(f"Output CSV: {out_info['path']} (valid={out_info['validation']['valid']})")
    print(
        f"Evaluation Summary: PASS={eval_summary.passed}, FAIL={eval_summary.failed}, BLOCKED={eval_summary.blocked}"
    )
    print(
        f"Usage: provider={usage_info['provider']}, model={usage_info['model_name']}, "
        f"calls={usage_info['calls']}, total_tokens={usage_info['total_tokens']}"
    )
    return 0 if out_info["validation"]["valid"] else 2


def cmd_serve(host: str, port: int, reload: bool) -> int:
    import uvicorn

    uvicorn.run("app.main:app", host=host, port=port, reload=reload, app_dir=str(BACKEND_DIR))
    return 0


def cmd_package() -> int:
    """Create code.zip excluding .venv, node_modules, secrets, caches, and temporary artifacts."""
    archive_path = ROOT_DIR / "code.zip"
    exclude_dirs = {
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        ".pytest_cache",
        ".git",
        "dist",
        ".vite",
        "_challenge_repo",
        "dataset",
        "outputs",
        "agent-trace",
    }
    exclude_files = {
        ".env",
        "code.zip",
        "output.csv",
        "chat_transcript.zip",
        "agent-trace.zip",
        "log.txt",
    }
    exclude_suffixes = {".pyc", ".pyo", ".log"}

    file_count = 0
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(ROOT_DIR.rglob("*")):
            if path.is_dir():
                continue
            rel = path.relative_to(ROOT_DIR)
            if any(part in exclude_dirs for part in rel.parts):
                continue
            if path.name in exclude_files or path.suffix.lower() in exclude_suffixes:
                continue
            # Exclude sensitive credential files if any exist
            if path.name.endswith(".key") or path.name.endswith(".pem") or "credentials" in path.name.lower():
                continue
            zf.write(path, arcname=str(rel).replace("\\", "/"))
            file_count += 1

    print(f"Created {archive_path} with {file_count} files.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="AdPilot AI CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="Inspect dataset discovery and SQLite schemas")

    p_proc = sub.add_parser("process", help="Run full agent + optimizer + evaluation pipeline")
    p_proc.add_argument(
        "--source",
        default="marketing_requests",
        choices=["marketing_requests", "sample_marketing_requests"],
    )
    p_proc.add_argument("--limit", type=int, default=None)
    p_proc.add_argument("--ai-eval", action="store_true")

    p_srv = sub.add_parser("serve", help="Start FastAPI backend server")
    p_srv.add_argument("--host", default=os.getenv("ADPILOT_HOST", "127.0.0.1"))
    p_srv.add_argument("--port", type=int, default=int(os.getenv("ADPILOT_PORT", "8000")))
    p_srv.add_argument("--reload", action="store_true")

    sub.add_parser("package", help="Build clean code.zip submission archive")

    args = parser.parse_args()
    if args.command == "status":
        return cmd_status()
    if args.command == "process":
        return cmd_process(args.source, args.limit, args.ai_eval)
    if args.command == "serve":
        return cmd_serve(args.host, args.port, args.reload)
    if args.command == "package":
        return cmd_package()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
