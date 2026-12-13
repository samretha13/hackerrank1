"""LangGraph orchestrator (7-agent pipeline) & tool-calling Marketing Strategist chat agent."""

from __future__ import annotations

import json
from typing import Any, TypedDict

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from app.agents.creative_agent import (
    run_creative_intelligence_node,
    run_creative_recommendation_node,
)
from app.agents.evaluation_agent import run_independent_evaluation_node
from app.agents.optimization_agent import (
    run_budget_optimization_node,
    run_comparison_intelligence_node,
)
from app.agents.research_agent import (
    run_client_intelligence_node,
    run_performance_research_node,
)
from app.database.repositories import ChallengeRepository, pick_field
from app.evaluation.evaluator import IndependentEvaluator
from app.models.decision_models import CaseDecisionPlan, EvidenceRef
from app.services.audit_service import AuditService
from app.services.llm_service import LLMService
from app.tools.campaign_tools import analyze_campaign_performance
from app.tools.client_tools import retrieve_client_brief_and_constraints
from app.tools.comparison_tools import compare_ads_and_tests
from app.tools.creative_tools import inspect_creative_assets
from app.tools.delivery_tools import inspect_delivery_dimensions
from app.tools.evidence_tools import assess_evidence_and_confidence, build_counterfactuals


class MarketingPipelineState(TypedDict, total=False):
    case_id: str
    source: str | None
    is_simulation: bool
    override_budget_usd: float | None
    override_protected_limit: float | None
    excluded_scope_ids: list[str]
    excluded_ad_ids: list[str]
    allow_low_confidence_exploration: bool
    run_ai_evaluator: bool
    retry_count: int

    bundle: dict[str, Any]
    client_context: dict[str, Any]
    performance_data: dict[str, Any]
    delivery_dims: dict[str, Any]
    creative_data: dict[str, Any]
    comparison_data: dict[str, Any]
    optimization_result: dict[str, Any]
    confidence: Any
    all_comparisons: list[Any]
    counterfactuals: list[Any]
    creative_recommendations: list[Any]
    synthesized_rationale: str | None
    plan: CaseDecisionPlan
    evaluation_result: Any
    audit_steps: list[dict[str, Any]]


class ChatGraphState(TypedDict):
    messages: list[Any]


class MarketingAgentOrchestrator:
    """Executes the full 7-agent LangGraph decision workflow and conversational strategist."""

    def __init__(
        self,
        repo: ChallengeRepository,
        llm_service: LLMService,
        audit_service: AuditService,
    ) -> None:
        self.repo = repo
        self.llm_service = llm_service
        self.audit_service = audit_service
        self.evaluator = IndependentEvaluator(repo=repo, llm_service=llm_service)
        self._pipeline_graph = self._compile_pipeline_graph()

    def _compile_pipeline_graph(self):
        graph = StateGraph(MarketingPipelineState)

        def node_client(state: MarketingPipelineState) -> dict[str, Any]:
            return run_client_intelligence_node(state, self.repo)

        def node_perf(state: MarketingPipelineState) -> dict[str, Any]:
            return run_performance_research_node(state, self.repo)

        def node_creative(state: MarketingPipelineState) -> dict[str, Any]:
            return run_creative_intelligence_node(state, self.repo)

        def node_compare(state: MarketingPipelineState) -> dict[str, Any]:
            return run_comparison_intelligence_node(state, self.repo)

        def node_optimize(state: MarketingPipelineState) -> dict[str, Any]:
            return run_budget_optimization_node(state)

        def node_creative_rec(state: MarketingPipelineState) -> dict[str, Any]:
            result = run_creative_recommendation_node(state, self.llm_service)
            # Optional LLM synthesis of executive rationale when API key is configured
            provider, _ = self.llm_service.get_active_info()
            if provider != "deterministic" and not state.get("is_simulation"):
                ctx = state["client_context"]
                opt = state["optimization_result"]
                conf = state["confidence"]
                prompt = (
                    f"Case {state['case_id']}: Objective={ctx.get('primary_objective')}, "
                    f"QualifyingOutcome={ctx.get('qualifying_outcome')}, Budget=${ctx.get('budget_usd')}, "
                    f"Protected={ctx.get('protected_metric_name')} <= {ctx.get('protected_metric_limit')}. "
                    f"Allocated=${opt['allocated_total_usd']}, Unallocated=${opt['unallocated_budget_usd']}. "
                    f"Allocations={[a.model_dump() for a in opt['allocations']]}. "
                    f"Rejected={opt['rejected_candidates']}. Confidence={conf.explanation}. "
                    f"Write a concise 3-4 sentence evidence-backed executive rationale citing exact IDs and numbers."
                )
                ai_rationale, _ = self.llm_service.invoke_text(
                    system_prompt=(
                        "You are AdPilot AI. Summarize the exact computed allocation plan faithfully. "
                        "Never invent metrics, files, or post-cutoff claims."
                    ),
                    user_prompt=prompt,
                    case_id=str(state["case_id"]),
                    purpose="case_rationale_synthesis",
                )
                if ai_rationale:
                    result["synthesized_rationale"] = ai_rationale.strip()
            return result

        def node_evaluate(state: MarketingPipelineState) -> dict[str, Any]:
            return run_independent_evaluation_node(state, self.evaluator)

        def route_after_eval(state: MarketingPipelineState) -> str:
            verdict = state.get("evaluation_result")
            retries = int(state.get("retry_count", 0))
            if (
                verdict is not None
                and verdict.verdict == "FAIL"
                and retries < 1
                and not state.get("is_simulation")
            ):
                return "retry_optimize"
            return "done"

        def node_prepare_retry(state: MarketingPipelineState) -> dict[str, Any]:
            return {
                "retry_count": int(state.get("retry_count", 0)) + 1,
                "synthesized_rationale": None,
            }

        graph.add_node("client_intelligence", node_client)
        graph.add_node("performance_research", node_perf)
        graph.add_node("creative_intelligence", node_creative)
        graph.add_node("comparison_intelligence", node_compare)
        graph.add_node("budget_optimization", node_optimize)
        graph.add_node("creative_recommendation", node_creative_rec)
        graph.add_node("independent_evaluation", node_evaluate)
        graph.add_node("prepare_retry", node_prepare_retry)

        graph.add_edge(START, "client_intelligence")
        graph.add_edge("client_intelligence", "performance_research")
        graph.add_edge("performance_research", "creative_intelligence")
        graph.add_edge("creative_intelligence", "comparison_intelligence")
        graph.add_edge("comparison_intelligence", "budget_optimization")
        graph.add_edge("budget_optimization", "creative_recommendation")
        graph.add_edge("creative_recommendation", "independent_evaluation")
        graph.add_conditional_edges(
            "independent_evaluation",
            route_after_eval,
            {"retry_optimize": "prepare_retry", "done": END},
        )
        graph.add_edge("prepare_retry", "budget_optimization")

        return graph.compile()

    def analyze_case(
        self,
        case_id: str,
        source: str | None = None,
        is_simulation: bool = False,
        override_budget_usd: float | None = None,
        override_protected_limit: float | None = None,
        excluded_scope_ids: list[str] | None = None,
        excluded_ad_ids: list[str] | None = None,
        allow_low_confidence_exploration: bool = False,
        run_ai_evaluator: bool = False,
    ) -> CaseDecisionPlan:
        """Run the compiled LangGraph workflow for a single case_id."""
        initial_state: MarketingPipelineState = {
            "case_id": str(case_id),
            "source": source,
            "is_simulation": is_simulation,
            "override_budget_usd": override_budget_usd,
            "override_protected_limit": override_protected_limit,
            "excluded_scope_ids": excluded_scope_ids or [],
            "excluded_ad_ids": excluded_ad_ids or [],
            "allow_low_confidence_exploration": allow_low_confidence_exploration,
            "run_ai_evaluator": run_ai_evaluator,
            "retry_count": 0,
            "audit_steps": [],
        }
        final_state = self._pipeline_graph.invoke(initial_state)
        plan: CaseDecisionPlan = final_state["plan"]
        if not is_simulation:
            self.audit_service.record_case_audit(
                case_id=plan.case_id,
                steps=plan.audit_steps,
                evidence_refs=[r.model_dump() for r in plan.evidence_refs],
                verdict=plan.evaluation.verdict if plan.evaluation else None,
            )
        return plan

    # ------------------------------------------------------------------
    # Conversational Tool-Calling AI Marketing Strategist
    # ------------------------------------------------------------------

    def _build_chat_tools(self, collected_refs: list[EvidenceRef], tools_invoked: list[str]):
        repo = self.repo
        orchestrator = self

        @tool
        def get_client_brief_tool(case_id: str) -> str:
            """Retrieve client brief, primary objective, qualifying outcome, budget, protected limit, and eligible scopes for case_id."""
            tools_invoked.append("get_client_brief_tool")
            res = retrieve_client_brief_and_constraints(repo, case_id)
            collected_refs.extend(res.get("evidence_refs", []))
            compact = {k: v for k, v in res.items() if k != "evidence_refs"}
            for s in compact.get("eligible_scopes", []) + compact.get("ineligible_scopes", []):
                s.pop("_raw", None)
            return json.dumps(compact, default=str)

        @tool
        def get_performance_metrics_tool(case_id: str) -> str:
            """Retrieve pre-cutoff delivery funnel, qualifying outcomes, CPO, and protected secondary metrics by scope and ad."""
            tools_invoked.append("get_performance_metrics_tool")
            bundle = repo.get_case_bundle(case_id)
            ctx = retrieve_client_brief_and_constraints(repo, case_id, bundle=bundle)
            perf = analyze_campaign_performance(repo, case_id, bundle=bundle, client_context=ctx)
            dims = inspect_delivery_dimensions(repo, case_id, bundle=bundle, client_context=ctx, performance_data=perf)
            collected_refs.extend(perf.get("evidence_refs", []))
            return json.dumps(
                {
                    "totals": perf["totals"],
                    "pair_metrics": dims["enriched_pairs"],
                    "by_market": dims["by_market"],
                    "by_placement": dims["by_placement"],
                    "post_cutoff_excluded": perf["post_cutoff_excluded_count"],
                    "evidence_gaps": perf["evidence_gaps"],
                },
                default=str,
            )

        @tool
        def inspect_creatives_tool(case_id: str) -> str:
            """Inspect ad copy, creative versions, media availability on disk, and video segment timestamps."""
            tools_invoked.append("inspect_creatives_tool")
            res = inspect_creative_assets(repo, case_id)
            collected_refs.extend(res.get("evidence_refs", []))
            compact = {k: v for k, v in res.items() if k != "evidence_refs"}
            return json.dumps(compact, default=str)

        @tool
        def compare_ads_tool(case_id: str) -> str:
            """Compare advertisements, creative versions, languages, markets, and completed A/B tests."""
            tools_invoked.append("compare_ads_tool")
            bundle = repo.get_case_bundle(case_id)
            ctx = retrieve_client_brief_and_constraints(repo, case_id, bundle=bundle)
            perf = analyze_campaign_performance(repo, case_id, bundle=bundle, client_context=ctx)
            dims = inspect_delivery_dimensions(repo, case_id, bundle=bundle, client_context=ctx, performance_data=perf)
            cre = inspect_creative_assets(repo, case_id, bundle=bundle)
            cmp = compare_ads_and_tests(repo, case_id, bundle=bundle, client_context=ctx, delivery_dims=dims, creative_data=cre)
            collected_refs.extend(cmp.get("evidence_refs", []))
            return json.dumps(
                {
                    "comparisons": [c.model_dump() for c in cmp["comparisons"]],
                    "ab_warnings": cmp["ab_warnings"],
                },
                default=str,
            )

        @tool
        def optimize_and_explain_plan_tool(case_id: str) -> str:
            """Run full constrained budget optimization, creative recommendations, counterfactuals, and independent evaluation."""
            tools_invoked.append("optimize_and_explain_plan_tool")
            plan = orchestrator.analyze_case(case_id)
            collected_refs.extend(plan.evidence_refs)
            return json.dumps(
                {
                    "client_budget_usd": plan.client_budget_usd,
                    "allocations": [a.model_dump() for a in plan.allocations],
                    "unallocated_budget_usd": plan.unallocated_budget_usd,
                    "creative_recommendations": [c.model_dump() for c in plan.creative_recommendations],
                    "comparisons": [c.model_dump() for c in plan.comparisons],
                    "confidence": plan.confidence.model_dump(),
                    "counterfactuals": [cf.model_dump() for cf in plan.counterfactuals],
                    "evaluation_verdict": plan.evaluation.verdict if plan.evaluation else None,
                    "rationale": plan.rationale,
                },
                default=str,
            )

        return [
            get_client_brief_tool,
            get_performance_metrics_tool,
            inspect_creatives_tool,
            compare_ads_tool,
            optimize_and_explain_plan_tool,
        ]

    def chat(
        self,
        question: str,
        case_id: str | None = None,
        campaign_id: str | None = None,
        history: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        """Answer user marketing questions using real LangGraph tools and evidence retrieval."""
        resolved_case_id = case_id
        if not resolved_case_id and campaign_id:
            for req in (
                self.repo.get_requests("marketing_requests")
                or self.repo.get_requests("sample_marketing_requests")
            ):
                if str(pick_field(req, "campaign_id", default="")) == str(campaign_id):
                    resolved_case_id = str(pick_field(req, "case_id", "request_id"))
                    break
        if not resolved_case_id:
            reqs = (
                self.repo.get_requests("marketing_requests")
                or self.repo.get_requests("sample_marketing_requests")
            )
            if reqs:
                resolved_case_id = str(pick_field(reqs[0], "case_id", "request_id"))

        if not resolved_case_id:
            return {
                "answer": (
                    "No dataset requests are currently loaded in `dataset/`. "
                    "Please upload or place the official challenge dataset into `dataset/` "
                    "so AdPilot AI can query campaign briefs, delivery reports, creatives, and budgets."
                ),
                "case_id": None,
                "tools_invoked": [],
                "evidence_refs": [],
                "provider": "deterministic",
                "model": "rule-scipy-engine",
                "token_usage": {"calls": 0, "tokens": "unavailable"},
            }

        collected_refs: list[EvidenceRef] = []
        tools_invoked: list[str] = []
        tools = self._build_chat_tools(collected_refs, tools_invoked)

        model = self.llm_service.build_chat_model(temperature=0.1)
        provider, model_name = self.llm_service.get_active_info()

        if model is not None:
            try:
                bound_model = model.bind_tools(tools)

                def agent_node(state: ChatGraphState):
                    resp = bound_model.invoke(state["messages"])
                    in_t, out_t, tot_t = self.llm_service.extract_token_usage(resp)
                    self.audit_service.usage.record_llm_call(
                        provider=provider,
                        model_name=model_name,
                        input_tokens=in_t,
                        output_tokens=out_t,
                        total_tokens=tot_t,
                        case_id=resolved_case_id,
                        purpose="strategist_chat",
                    )
                    return {"messages": list(state["messages"]) + [resp]}

                chat_graph = StateGraph(ChatGraphState)
                chat_graph.add_node("agent", agent_node)
                chat_graph.add_node("tools", ToolNode(tools))
                chat_graph.add_edge(START, "agent")
                chat_graph.add_conditional_edges("agent", tools_condition)
                chat_graph.add_edge("tools", "agent")
                compiled = chat_graph.compile()

                msgs: list[Any] = [
                    SystemMessage(
                        content=(
                            f"You are AdPilot AI, an autonomous evidence-based marketing strategist. "
                            f"Always call tools to inspect real database records for case_id='{resolved_case_id}' before answering. "
                            f"Never invent metrics, never confuse CTR with qualifying outcomes, and cite exact ad/scope/comparison IDs."
                        )
                    )
                ]
                for turn in (history or [])[-6:]:
                    role = turn.get("role", "user")
                    content = turn.get("content", "")
                    if role == "assistant":
                        msgs.append(AIMessage(content=content))
                    else:
                        msgs.append(HumanMessage(content=content))
                msgs.append(HumanMessage(content=f"[Active case_id={resolved_case_id}] {question}"))

                out_state = compiled.invoke({"messages": msgs})
                final_msg = out_state["messages"][-1]
                answer_text = getattr(final_msg, "content", str(final_msg))
                return {
                    "answer": str(answer_text),
                    "case_id": resolved_case_id,
                    "tools_invoked": list(dict.fromkeys(tools_invoked)),
                    "evidence_refs": self._dedup_refs(collected_refs)[:25],
                    "provider": provider,
                    "model": model_name,
                    "token_usage": self.audit_service.usage.to_summary_dict(),
                }
            except Exception:
                # Fall through to deterministic tool-calling router if external API errors
                pass

        # Deterministic tool-calling execution path (runs exact same LangGraph tools!)
        return self._deterministic_chat_response(
            question=question,
            case_id=resolved_case_id,
            tools=tools,
            tools_invoked=tools_invoked,
            collected_refs=collected_refs,
        )

    def _deterministic_chat_response(
        self,
        question: str,
        case_id: str,
        tools: list[Any],
        tools_invoked: list[str],
        collected_refs: list[EvidenceRef],
    ) -> dict[str, Any]:
        q_low = question.lower()
        tool_map = {t.name: t for t in tools}

        # Invoke targeted real tools based on question intent
        brief_json = json.loads(tool_map["get_client_brief_tool"].invoke({"case_id": case_id}))
        plan_json = json.loads(tool_map["optimize_and_explain_plan_tool"].invoke({"case_id": case_id}))

        lines: list[str] = [
            f"### Analysis for Case `{case_id}` (Campaign `{brief_json.get('campaign_id')}`)"
        ]

        if any(k in q_low for k in ("compare", "a/b", "ab test", "versus", "vs")):
            cmp_json = json.loads(tool_map["compare_ads_tool"].invoke({"case_id": case_id}))
            comps = cmp_json.get("comparisons", [])
            if comps:
                lines.append("**Ad & A/B Comparisons:**")
                for c in comps:
                    lines.append(
                        f"- `{c['comparison_type']}` ({c['status']}): {c['control_arm']} vs {c['variant_arm']} — "
                        f"Primary: {c.get('primary_metric_movement') or c.get('hypothesis')}; {c.get('summary')}"
                    )
            else:
                lines.append("No historical comparisons or A/B tests found in `ab_tests.sqlite` for this case.")

        if any(k in q_low for k in ("creative", "image", "video", "copy", "headline", "cta", "test next")):
            cre_json = json.loads(tool_map["inspect_creatives_tool"].invoke({"case_id": case_id}))
            recs = plan_json.get("creative_recommendations", [])
            lines.append("**Creative Recommendations:**")
            for r in recs:
                lines.append(
                    f"- `{r.get('ad_id') or r.get('creative_id')}` (`{r['action']}`): "
                    f"Keep: {r['what_to_keep']} | Change: {r['what_to_change']} | Expected: {r['expected_primary_metric_improvement']}"
                )
            if cre_json.get("inspection_warnings"):
                lines.append("**Media Inspection Notes:** " + "; ".join(cre_json["inspection_warnings"]))

        if any(k in q_low for k in ("unallocated", "evidence", "change", "counterfactual", "why")):
            lines.append(
                f"**Budget & Unallocated Reserve:** Client budget is `${plan_json['client_budget_usd']:,.2f}`; "
                f"unallocated reserve is `${plan_json['unallocated_budget_usd']:,.2f}`. "
                f"Evidence confidence: {plan_json['confidence']['overall_label']} "
                f"({plan_json['confidence']['heuristic_score_0_to_100']}/100, heuristic)."
            )
            lines.append("**What Evidence Would Change This Decision (Hypothetical Counterfactuals):**")
            for cf in plan_json.get("counterfactuals", []):
                lines.append(f"- **{cf['scenario_name']}**: {cf['hypothetical_assumption']} → {cf['impact_on_allocation']}")

        if not any(
            k in q_low
            for k in ("compare", "a/b", "vs", "creative", "image", "video", "copy", "test next", "unallocated", "evidence", "counterfactual")
        ) or any(k in q_low for k in ("budget", "allocate", "which ads", "spend", "recommend")):
            allocs = plan_json.get("allocations", [])
            if allocs:
                lines.append("**Recommended Budget Allocations:**")
                for a in allocs:
                    lines.append(
                        f"- Scope `{a['scope_id']}` / Ad `{a['ad_id']}` ({a.get('market')} · {a.get('placement')}): "
                        f"**${a['allocated_budget_usd']:,.2f}** (Expected outcomes: {a['expected_outcomes']}, "
                        f"Expected CPO: ${a['expected_cost_per_outcome_usd']})"
                    )
            else:
                lines.append(
                    f"**Recommended Allocations:** $0.00 rolled out; full `${plan_json['unallocated_budget_usd']:,.2f}` retained unallocated."
                )

        lines.append(f"\n**Executive Rationale:** {plan_json['rationale']}")
        lines.append(f"**Independent Evaluator Verdict:** `{plan_json.get('evaluation_verdict')}`")

        return {
            "answer": "\n\n".join(lines),
            "case_id": case_id,
            "tools_invoked": list(dict.fromkeys(tools_invoked)),
            "evidence_refs": self._dedup_refs(collected_refs)[:25],
            "provider": "deterministic",
            "model": "rule-scipy-engine",
            "token_usage": self.audit_service.usage.to_summary_dict(),
        }

    @staticmethod
    def _dedup_refs(refs: list[EvidenceRef]) -> list[EvidenceRef]:
        seen: set[tuple[str, str, str | None]] = set()
        out: list[EvidenceRef] = []
        for r in refs:
            key = (r.source_db, r.source_table, r.record_id)
            if key not in seen:
                seen.add(key)
                out.append(r)
        return out
