# AdPilot AI System Architecture

## Data Flow & Isolation Guarantees

1. **Dynamic Schema Introspection (`backend/app/database/connections.py`)**:
   - Opens `.sqlite` databases read-only (`?mode=ro`).
   - Queries `sqlite_master` for all tables and views rather than assuming a single table name.
   - Inspects `PRAGMA table_info` and `PRAGMA foreign_key_list` dynamically and executes parameterized SQL (`WHERE CAST("col" AS TEXT) IN (?, ...)`).
2. **Relationship Chain & Cutoff Filtering (`backend/app/database/repositories.py`)**:
   - `case_id` -> `case_scopes.sqlite` (separating client scopes from peer/competitor scopes).
   - `scope_id` -> `delivery_report.sqlite` (strictly filtered `<= as_of`).
   - `ad_id` -> `ads.sqlite` + `ad_limits.sqlite` + `media/` + `video_segment_metrics.sqlite`.
   - `delivery_id` -> `outcome_reports.sqlite` + `secondary_reports.sqlite` + `ab_tests.sqlite` (strictly `<= as_of`).
3. **LangGraph Orchestration (`backend/app/agents/marketing_agent.py`)**:
   - Sequential pipeline graph across all 7 specialized agent roles with a bounded self-correction conditional edge when Agent 7 detects a fixable `FAIL`.
   - ReAct-style `ToolNode` conversational strategist graph for interactive Q&A.
4. **Constrained Optimization (`backend/app/optimizer/budget_optimizer.py`)**:
   - SciPy SLSQP nonlinear concave response model $\hat{y}_i(x_i) = y_{\text{hist}} (x_i / x_{\text{hist}})^\alpha \cdot \text{haircut}$ enforcing budget, eligibility, scope limits, ad limits, fulfillment caps, and protected metric guardrails.
5. **Independent Verification (`backend/app/evaluation/evaluator.py`)**:
   - 15 deterministic checks re-querying raw SQLite tables directly, assigning `PASS`, `FAIL`, or `BLOCKED` verdicts.
