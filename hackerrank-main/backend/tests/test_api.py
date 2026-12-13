"""FastAPI integration tests covering health, dashboard, campaigns, simulator, evaluation, and downloads."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

import app.main as main_mod
from app.config import Settings
from app.database.repositories import ChallengeRepository
from app.evaluation.evaluator import IndependentEvaluator
from app.services.audit_service import AuditService
from app.services.ingestion import DatasetIngestionService
from app.services.llm_service import LLMService
from app.services.report_service import ReportService
from app.agents.marketing_agent import MarketingAgentOrchestrator
from tests.fixtures.build_synthetic_dataset import create_synthetic_challenge_fixture


def _rebind_container(tmp_path: Path) -> None:
    ds = create_synthetic_challenge_fixture(tmp_path)
    out_dir = tmp_path / "outputs"
    eval_dir = tmp_path / "evaluation"
    settings = Settings(
        llm_provider="deterministic",
        dataset_dir=str(ds),
        outputs_dir=str(out_dir),
        evaluation_dir=str(eval_dir),
    )
    c = main_mod.container
    c.settings = settings
    c.repo = ChallengeRepository(ds)
    c.audit = AuditService(eval_dir)
    c.llm = LLMService(settings, c.audit)
    c.ingestion = DatasetIngestionService(c.repo)
    c.orchestrator = MarketingAgentOrchestrator(c.repo, c.llm, c.audit)
    c.evaluator = IndependentEvaluator(c.repo, c.llm)
    c.reports = ReportService(c.repo, c.audit, out_dir, eval_dir)
    c.cached_plans.clear()
    c.cached_evaluations.clear()


def test_api_end_to_end(tmp_path: Path) -> None:
    _rebind_container(tmp_path)
    client = TestClient(main_mod.app)

    assert client.get("/api/health").json()["dataset_ready"] is True
    assert client.get("/api/files/status").json()["scored_requests_count"] == 2

    batch = client.post(
        "/api/agent/batch",
        json={"source": "marketing_requests", "write_outputs": True},
    )
    assert batch.status_code == 200
    assert batch.json()["processed_count"] == 2
    assert batch.json()["output"]["validation"]["valid"] is True

    dash = client.get("/api/dashboard/summary")
    assert dash.status_code == 200
    assert dash.json()["requests_processed"] == 2

    sim = client.post(
        "/api/optimizer/run",
        json={"case_id": "CASE_RETAIL_01", "hypothetical_budget_usd": 8000.0},
    )
    assert sim.status_code == 200
    assert sim.json()["is_simulation"] is True
    assert sim.json()["simulated_plan"]["client_budget_usd"] == 8000.0

    chat = client.post(
        "/api/agent/chat",
        json={"case_id": "CASE_RETAIL_01", "question": "Which ads should receive more budget?"},
    )
    assert chat.status_code == 200
    assert len(chat.json()["tools_invoked"]) >= 1

    ev = client.get("/api/evaluation/summary")
    assert ev.status_code == 200
    assert ev.json()["passed"] == 1
    assert ev.json()["blocked"] == 1

    dl = client.get("/api/reports/download/output.csv")
    assert dl.status_code == 200
    assert "CASE_RETAIL_01" in dl.text

    media = client.get("/api/media/ad_101_hero.png")
    assert media.status_code == 200
