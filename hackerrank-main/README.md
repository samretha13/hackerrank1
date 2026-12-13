# AdPilot AI — Autonomous Marketing Intelligence & Evidence-Based Budget Optimization Agent

AdPilot AI is an autonomous, tool-using multi-agent marketing decision system built with **LangGraph**, **FastAPI**, **NumPy/SciPy**, and **React + Vite + Tailwind CSS + Recharts**.

It ingests multi-database advertising records via SQLite schema introspection, enforces strict `as_of` evidence cutoffs, inspects creative copy/media/video segments, validates historical A/B comparisons, solves constrained nonlinear budget optimization, designs future A/B experiments, and independently audits every recommendation across 15 verification checks.

## Architecture Overview

1. **Agent 1 — Client Intelligence (`backend/app/agents/research_agent.py`)**: Retrieves campaign brief, primary objective, qualifying business outcome, fixed budget, protected secondary metric limit, campaign deadline, and scope eligibility.
2. **Agent 2 — Performance Research (`backend/app/agents/research_agent.py`)**: Joins `delivery_report.sqlite` -> `outcome_reports.sqlite` -> `secondary_reports.sqlite` by `delivery_id`, computes true funnel & protected metrics from underlying numerators/denominators, and excludes any record published after `as_of`.
3. **Agent 3 — Creative Intelligence (`backend/app/agents/creative_agent.py`)**: Inspects ad copy (`ads.sqlite`), verifies disk presence and image metadata (`media/` via Pillow), and analyzes video segment retention/drop-off timestamps (`video_segment_metrics.sqlite`).
4. **Agent 4 — Comparison Intelligence (`backend/app/agents/optimization_agent.py`)**: Validates completed A/B comparisons (`ab_tests.sqlite`), flags multi-variable confounders, runs dimension/language comparisons (both ad-copy and audience language), and designs future A/B tests with transparent cost math.
5. **Agent 5 — Budget Optimization (`backend/app/agents/optimization_agent.py`, `backend/app/optimizer/`)**: Uses NumPy and SciPy SLSQP with concave diminishing returns and conservative evidence caps to allocate budget across eligible placements while leaving unsupported budget unallocated (`unallocated_budget_usd = client_budget_usd - sum(rollout_allocations_usd)`).
6. **Agent 6 — Creative Recommendation (`backend/app/agents/creative_agent.py`)**: Produces practical keep/change creative recommendations and actionable creative briefs.
7. **Agent 7 — Independent Evaluator (`backend/app/agents/evaluation_agent.py`, `backend/app/evaluation/`)**: Independently re-queries repository records to run 15 deterministic verification checks (plus optional AI qualitative check) and assigns `PASS`, `FAIL`, or `BLOCKED` verdicts.

## Project Structure

- `backend/` — FastAPI API, LangGraph agents, tools, SciPy optimizer, SQLite introspection repository, independent evaluator, and pytest suite
- `frontend/` — 7-page React + Vite + Tailwind CSS + Recharts SaaS platform
- `dataset/` — Drop-in location for the official challenge datasets
- `outputs/` — Strict 8-column `output.csv` submission plans
- `evaluation/` — `evaluation.md`, `evaluation_results.csv`, `evaluation_summary.json`, `usage_report.md`, and `decision_audit_log.json`
- `docs/` — Architecture and data contract documentation
- `run.py` — Unified CLI entrypoint

## Setup & Execution

### 1. Backend Setup

```bash
cd backend
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux/macOS:
# source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Optional: Set `GEMINI_API_KEY` or `OPENAI_API_KEY` in `backend/.env`. Without an external API key, AdPilot AI runs seamlessly in `deterministic` mode using the same LangGraph tools and SciPy optimization engine.

### 2. Frontend Setup

```bash
cd frontend
npm install
npm run dev
```

### 3. Reproducing `output.csv` & Evaluation Reports

With the official challenge dataset in `dataset/`, run:

```bash
# Inspect dataset discovery and introspected SQLite schemas
python run.py status

# Process all 500 scored requests -> output.csv, outputs/output.csv, evaluation/evaluation.md & evaluation/usage_report.md
python run.py process --source marketing_requests

# Start the FastAPI backend server (http://127.0.0.1:8000)
python run.py serve

# Build clean submission archive code.zip
python run.py package
```

### 4. Comparisons, Independent Evaluation & Reproducibility

- **How Comparisons Are Used**: Agent 4 joins `ab_tests.sqlite` arms by `delivery_id` (`reported_on <= as_of`), separates varied attributes from `held_fixed`, flags multi-variable confounders rather than misattributing single-element causation, and proposes controlled future tests with `estimated_cost_usd`, `available_for_test_usd`, `fits_budget`, and `fits_deadline` (without deducting proposed test costs from `unallocated_budget_usd`).
- **How Decisions Are Independently Evaluated**: Agent 7 (`backend/app/evaluation/evaluator.py`) re-queries the SQLite repositories directly—without trusting upstream summaries—across 15 deterministic checks covering brief matching, scope eligibility, peer isolation, `as_of` cutoff compliance, latest snapshot deduplication, metric accuracy, creative traceability, A/B interpretation, budget arithmetic, ad/scope/capacity limits, `<=`/`>=` secondary metric guardrails, and output schema validity.
- **Model Costs & Reproducibility**: In `deterministic` mode (`ADPILOT_LLM_PROVIDER=deterministic` or when no external key is set), execution is 100% deterministic with `0` external LLM API calls. When Gemini or OpenAI keys are configured, actual call counts, input/output tokens, and estimated USD costs are recorded per run in `evaluation/usage_report.md` (with optional `temperature=0.1` minor phrasing variance in rationale text only).

### 5. Running Automated Tests

```bash
pytest -c backend/pytest.ini -v backend/tests
```
