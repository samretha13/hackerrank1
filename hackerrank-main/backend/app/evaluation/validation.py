"""Strict output CSV, JSON schema, budget arithmetic, and eligibility validators."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

REQUIRED_OUTPUT_COLUMNS: list[str] = [
    "case_id",
    "allocations_json",
    "unallocated_budget_usd",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
    "rationale",
]

JSON_ARRAY_COLUMNS: list[str] = [
    "allocations_json",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
]


def validate_output_row_schema(row: dict[str, Any]) -> list[str]:
    """Validate a single output CSV row against Phase 6 schema requirements."""
    errors: list[str] = []
    if not str(row.get("case_id", "")).strip():
        errors.append("Missing case_id.")

    try:
        unalloc = float(row.get("unallocated_budget_usd", ""))
        if unalloc < 0:
            errors.append(f"Negative unallocated_budget_usd: {unalloc}")
    except (TypeError, ValueError):
        errors.append(f"Invalid numeric unallocated_budget_usd: {row.get('unallocated_budget_usd')!r}")

    for col in JSON_ARRAY_COLUMNS:
        raw = row.get(col)
        if raw is None:
            errors.append(f"Missing column {col}.")
            continue
        try:
            parsed = json.loads(raw) if isinstance(raw, str) else raw
        except json.JSONDecodeError as exc:
            errors.append(f"Invalid JSON in {col}: {exc}")
            continue
        if not isinstance(parsed, list):
            errors.append(f"Column {col} must be a JSON array, got {type(parsed).__name__}.")
        elif not all(isinstance(item, dict) for item in parsed):
            errors.append(f"Column {col} must contain JSON objects only.")

    rationale = str(row.get("rationale", "")).strip()
    if not rationale:
        errors.append("Rationale cannot be empty.")

    return errors


def validate_output_csv_file(
    output_csv_path: Path,
    expected_case_ids: list[str] | None = None,
    expected_columns: list[str] | None = None,
) -> dict[str, Any]:
    """Validate outputs/output.csv for exact column names, order, JSON validity, and coverage."""
    target_cols = expected_columns or REQUIRED_OUTPUT_COLUMNS
    if not output_csv_path.exists():
        return {
            "valid": False,
            "row_count": 0,
            "errors": [f"Output file does not exist: {output_csv_path}"],
            "missing_case_ids": expected_case_ids or [],
            "duplicate_case_ids": [],
        }

    with output_csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = list(reader.fieldnames or [])
        rows = [dict(r) for r in reader]

    errors: list[str] = []
    if fieldnames != target_cols:
        errors.append(
            f"Exact column mismatch. Expected {target_cols}, found {fieldnames}."
        )

    seen_ids: set[str] = set()
    dup_ids: list[str] = []
    row_errors: list[dict[str, Any]] = []

    for idx, row in enumerate(rows):
        cid = str(row.get("case_id", "")).strip()
        if cid in seen_ids:
            dup_ids.append(cid)
        seen_ids.add(cid)
        errs = validate_output_row_schema(row)
        if errs:
            row_errors.append({"row_index": idx, "case_id": cid, "errors": errs})

    missing_ids: list[str] = []
    if expected_case_ids is not None:
        expected_set = [str(c).strip() for c in expected_case_ids]
        missing_ids = [c for c in expected_set if c not in seen_ids]
        if missing_ids:
            errors.append(
                f"Missing {len(missing_ids)} expected case_ids (first 5: {missing_ids[:5]})."
            )
        if len(rows) != len(expected_set):
            errors.append(
                f"Row count {len(rows)} does not match expected request count {len(expected_set)}."
            )

    if dup_ids:
        errors.append(f"Duplicate case_ids found: {dup_ids[:10]}")
    if row_errors:
        errors.append(f"{len(row_errors)} rows failed JSON/schema validation.")

    return {
        "valid": len(errors) == 0,
        "row_count": len(rows),
        "errors": errors,
        "row_errors": row_errors[:25],
        "missing_case_ids": missing_ids,
        "duplicate_case_ids": dup_ids,
    }
