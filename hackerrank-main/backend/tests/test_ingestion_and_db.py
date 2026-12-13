"""Tests for SQLite multi-table schema introspection and dataset ingestion."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from app.database.connections import SQLiteInspector
from app.database.repositories import ChallengeRepository
from app.services.ingestion import DatasetIngestionService
from tests.fixtures.build_synthetic_dataset import create_synthetic_challenge_fixture


def test_sqlite_introspection_discovers_multiple_tables(tmp_path: Path) -> None:
    ds = create_synthetic_challenge_fixture(tmp_path)
    inspector = SQLiteInspector(ds)
    schemas = inspector.discover_databases()

    assert "case_scopes.sqlite" in schemas
    cs_tables = schemas["case_scopes.sqlite"].tables
    assert "client_scopes" in cs_tables
    assert "peer_scopes" in cs_tables
    assert cs_tables["client_scopes"].row_count == 4


def test_repository_isolates_client_and_peer_records(tmp_path: Path) -> None:
    ds = create_synthetic_challenge_fixture(tmp_path)
    repo = ChallengeRepository(ds)
    bundle = repo.get_case_bundle("CASE_RETAIL_01")

    assert bundle["found"] is True
    assert bundle["campaign_id"] == "CAMP_RETAIL_1"
    assert len(bundle["client_scopes"]) == 3
    assert len(bundle["peer_scopes"]) == 1
    # Competitor ad AD_COMP_1 must be separated into competitor_ads, never client_ads
    client_ad_ids = {a["ad_id"] for a in bundle["client_ads"]}
    comp_ad_ids = {a["ad_id"] for a in bundle["competitor_ads"]}
    assert "AD_101" in client_ad_ids
    assert "AD_COMP_1" not in client_ad_ids
    assert "AD_COMP_1" in comp_ad_ids


def test_zip_ingestion_blocks_path_traversal_and_extracts_valid_files(tmp_path: Path) -> None:
    target_ds = tmp_path / "ds_upload"
    target_ds.mkdir()
    repo = ChallengeRepository(target_ds)
    svc = DatasetIngestionService(repo)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("dataset/marketing_requests.csv", "case_id,campaign_id\nC1,CP1\n")

    res = svc.ingest_uploaded_file("bundle.zip", buf.getvalue())
    assert "marketing_requests.csv" in res["files_written"]
    assert (target_ds / "marketing_requests.csv").exists()

    bad_buf = io.BytesIO()
    with zipfile.ZipFile(bad_buf, "w") as zf:
        zf.writestr("../../evil.txt", "bad")

    try:
        svc.ingest_uploaded_file("evil.zip", bad_buf.getvalue())
        assert False, "Expected ValueError for zip-slip path"
    except ValueError:
        pass
