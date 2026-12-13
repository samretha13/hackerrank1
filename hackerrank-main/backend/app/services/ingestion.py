"""Dataset discovery, validation of expected challenge files, and safe upload ingestion."""

from __future__ import annotations

import shutil
import zipfile
from io import BytesIO
from pathlib import Path
from typing import Any

from app.database.repositories import ChallengeRepository

EXPECTED_DATASET_ARTIFACTS: list[dict[str, str]] = [
    {"name": "marketing_requests.csv", "kind": "file", "role": "Scored marketing requests (e.g., 500 cases)"},
    {"name": "sample_marketing_requests.csv", "kind": "file", "role": "Sample calibration requests"},
    {"name": "sample_output.csv", "kind": "file", "role": "Worked sample plans"},
    {"name": "output.csv", "kind": "file", "role": "Submission header template"},
    {"name": "output_json.md", "kind": "file", "role": "JSON output field guide"},
    {"name": "campaign_briefs", "kind": "dir", "role": "Campaign objective, audience, budget, and deadline briefs"},
    {"name": "case_scopes.sqlite", "kind": "sqlite", "role": "Client & peer scopes, markets, placements, spend limits"},
    {"name": "ad_limits.sqlite", "kind": "sqlite", "role": "Ad-level spend and fulfillment limits"},
    {"name": "ads.sqlite", "kind": "sqlite", "role": "Client & competitor creative catalog"},
    {"name": "media", "kind": "dir", "role": "Original creative images and videos"},
    {"name": "delivery_report.sqlite", "kind": "sqlite", "role": "Delivery, engagement, and spending data"},
    {"name": "outcome_reports.sqlite", "kind": "sqlite", "role": "Funnel and qualifying outcome reports"},
    {"name": "secondary_reports.sqlite", "kind": "sqlite", "role": "Protected secondary metric reports"},
    {"name": "ab_tests.sqlite", "kind": "sqlite", "role": "Completed A/B test comparisons"},
    {"name": "video_segment_metrics.sqlite", "kind": "sqlite", "role": "Video segment retention & engagement metrics"},
]


class DatasetIngestionService:
    """Inspects dataset completeness, SQLite schemas, and ingests uploaded bundles."""

    def __init__(self, repo: ChallengeRepository) -> None:
        self.repo = repo

    def get_status(self) -> dict[str, Any]:
        dataset_dir = self.repo.dataset_dir
        schemas = self.repo.inspector.discover_databases()
        schema_summary = self.repo.inspector.list_schemas_summary()

        items: list[dict[str, Any]] = []
        present_count = 0
        for spec in EXPECTED_DATASET_ARTIFACTS:
            target = dataset_dir / spec["name"]
            exists = target.is_dir() if spec["kind"] == "dir" else target.is_file()
            detail: dict[str, Any] = {
                "name": spec["name"],
                "kind": spec["kind"],
                "role": spec["role"],
                "present": exists,
            }
            if exists:
                present_count += 1
                if spec["kind"] == "sqlite" and spec["name"] in schema_summary:
                    db_info = schema_summary[spec["name"]]
                    detail["table_count"] = db_info["table_count"]
                    detail["tables"] = {
                        tname: {
                            "row_count": tinfo["row_count"],
                            "columns": [c["name"] for c in tinfo["columns"]],
                        }
                        for tname, tinfo in db_info["tables"].items()
                    }
                elif spec["kind"] == "dir":
                    files = [p for p in target.rglob("*") if p.is_file()]
                    detail["file_count"] = len(files)
                elif target.suffix.lower() == ".csv":
                    detail["row_count"] = len(self.repo.read_csv_rows(spec["name"]))
            items.append(detail)

        scored_count = len(self.repo.get_requests("marketing_requests"))
        sample_count = len(self.repo.get_requests("sample_marketing_requests"))
        dataset_ready = scored_count > 0 and len(schemas) > 0

        return {
            "dataset_dir": str(dataset_dir),
            "dataset_ready": dataset_ready,
            "present_artifacts": present_count,
            "total_expected_artifacts": len(EXPECTED_DATASET_ARTIFACTS),
            "scored_requests_count": scored_count,
            "sample_requests_count": sample_count,
            "artifacts": items,
            "sqlite_schemas": schema_summary,
        }

    def ingest_uploaded_file(self, filename: str, content: bytes) -> dict[str, Any]:
        """Safely ingest an uploaded dataset file or .zip archive into dataset_dir."""
        dataset_dir = self.repo.dataset_dir
        dataset_dir.mkdir(parents=True, exist_ok=True)
        safe_name = Path(filename).name

        extracted_files: list[str] = []
        if safe_name.lower().endswith(".zip"):
            dataset_resolved = dataset_dir.resolve()
            with zipfile.ZipFile(BytesIO(content)) as zf:
                for member in zf.infolist():
                    if member.is_dir():
                        continue
                    rel = Path(member.filename)
                    # Strip leading 'dataset/' wrapper folder if zip contains one
                    parts = [p for p in rel.parts if p not in ("", ".")]
                    if parts and parts[0].lower() == "dataset":
                        parts = parts[1:]
                    if not parts:
                        continue
                    dest = (dataset_resolved / Path(*parts)).resolve()
                    if not str(dest).startswith(str(dataset_resolved)):
                        raise ValueError(f"Unsafe zip member path blocked: {member.filename}")
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(member) as src, dest.open("wb") as out:
                        shutil.copyfileobj(src, out)
                    extracted_files.append(str(dest.relative_to(dataset_resolved)))
        else:
            dest = (dataset_dir / safe_name).resolve()
            if not str(dest).startswith(str(dataset_dir.resolve())):
                raise ValueError("Unsafe upload path.")
            dest.write_bytes(content)
            extracted_files.append(safe_name)

        self.repo.refresh()
        return {
            "uploaded_filename": safe_name,
            "files_written": extracted_files,
            "status": self.get_status(),
        }
