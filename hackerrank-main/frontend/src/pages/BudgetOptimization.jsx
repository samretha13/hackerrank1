import React, { useEffect, useState } from 'react';
import { Play, ShieldCheck, Sliders, AlertTriangle } from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { StatusBadge } from '../components/StatusBadge';
import { useApiData } from '../hooks/useApiData';
import { api } from '../services/api';
import { formatUsd } from '../utils/formatters';

export function BudgetOptimization() {
  const { data: casesData } = useApiData(() => api.getCases('marketing_requests', 200), []);
  const [selectedCaseId, setSelectedCaseId] = useState('');
  const [caseDetail, setCaseDetail] = useState(null);
  const [loading, setLoading] = useState(false);

  // What-If Simulation state
  const [simBudget, setSimBudget] = useState('');
  const [simProtLimit, setSimProtLimit] = useState('');
  const [allowExploration, setAllowExploration] = useState(false);
  const [simResult, setSimResult] = useState(null);
  const [simRunning, setSimRunning] = useState(false);

  const cases = casesData?.cases || [];

  useEffect(() => {
    if (!selectedCaseId && cases.length > 0) {
      setSelectedCaseId(cases[0].case_id);
    }
  }, [cases, selectedCaseId]);

  useEffect(() => {
    if (!selectedCaseId) return;
    let cancelled = false;
    setLoading(true);
    setSimResult(null);
    api
      .getCaseDetail(selectedCaseId)
      .then((res) => {
        if (!cancelled) {
          setCaseDetail(res);
          setSimBudget(String(res.plan?.client_budget_usd || ''));
          setSimProtLimit(
            res.plan?.protected_metric_limit !== null &&
              res.plan?.protected_metric_limit !== undefined
              ? String(res.plan.protected_metric_limit)
              : ''
          );
        }
      })
      .catch(() => {
        if (!cancelled) setCaseDetail(null);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedCaseId]);

  const runSimulation = async (e) => {
    e.preventDefault();
    if (!selectedCaseId || !simBudget) return;
    setSimRunning(true);
    try {
      const res = await api.simulateBudget({
        case_id: selectedCaseId,
        hypothetical_budget_usd: Number(simBudget),
        hypothetical_protected_limit: simProtLimit === '' ? null : Number(simProtLimit),
        allow_low_confidence_exploration: allowExploration,
      });
      setSimResult(res);
    } finally {
      setSimRunning(false);
    }
  };

  const activePlan = simResult ? simResult.simulated_plan : caseDetail?.plan;
  const submittedPlan = caseDetail?.plan;
  const scopes = caseDetail?.scopes || [];
  const adLimits = caseDetail?.ad_limits || [];

  const allocs = activePlan?.allocations || [];
  const allocatedSum = allocs.reduce((acc, a) => acc + (a.allocated_budget_usd || 0), 0);

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">
            Constrained Budget Optimization & What-If Simulator
          </h3>
          <p className="text-xs text-slate-500">
            SciPy SLSQP allocation respecting eligibility, spend limits, fulfillment caps, and protected metric guardrails.
          </p>
        </div>
        <select
          value={selectedCaseId}
          onChange={(e) => setSelectedCaseId(e.target.value)}
          className="rounded-lg border border-slate-200 px-3 py-2 text-xs font-medium"
        >
          {cases.length === 0 ? (
            <option value="">No cases loaded</option>
          ) : (
            cases.map((c) => (
              <option key={c.case_id} value={c.case_id}>
                {c.case_id} ({formatUsd(c.budget_usd)})
              </option>
            ))
          )}
        </select>
      </div>

      {simResult && (
        <div className="rounded-xl border border-violet-300 bg-violet-50 p-4 text-xs text-violet-950 flex items-center justify-between gap-4">
          <div className="flex items-center gap-2.5">
            <AlertTriangle className="h-4 w-4 text-violet-700 shrink-0" />
            <span className="font-semibold">
              {simResult.simulation_notice}
            </span>
          </div>
          <button
            onClick={() => setSimResult(null)}
            className="rounded-md bg-white border border-violet-200 px-2.5 py-1 text-[11px] font-medium text-violet-800 hover:bg-violet-100"
          >
            Reset to Submitted Plan
          </button>
        </div>
      )}

      {loading ? (
        <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
          Running constrained budget optimizer...
        </div>
      ) : !activePlan ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500">
          Load a dataset to inspect budget optimization plans and run what-if simulations.
        </div>
      ) : (
        <>
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
            {/* Interactive What-If Simulator */}
            <form
              onSubmit={runSimulation}
              className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm space-y-4"
            >
              <div className="flex items-center gap-2">
                <Sliders className="h-4 w-4 text-violet-600" />
                <h4 className="text-sm font-semibold text-slate-900">
                  Interactive What-If Simulator
                </h4>
              </div>
              <div className="space-y-3 text-xs">
                <div>
                  <label className="block font-medium text-slate-700 mb-1">
                    Hypothetical Budget (USD)
                  </label>
                  <input
                    type="number"
                    min="1"
                    step="50"
                    value={simBudget}
                    onChange={(e) => setSimBudget(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                  <p className="mt-1 text-[11px] text-slate-500">
                    Actual submitted budget: {formatUsd(submittedPlan?.client_budget_usd)}
                  </p>
                </div>
                <div>
                  <label className="block font-medium text-slate-700 mb-1">
                    Hypothetical Protected Limit ({activePlan.protected_metric_name || 'metric'})
                  </label>
                  <input
                    type="number"
                    step="0.01"
                    value={simProtLimit}
                    onChange={(e) => setSimProtLimit(e.target.value)}
                    placeholder="Default from brief"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <label className="flex items-center gap-2 text-xs text-slate-700">
                  <input
                    type="checkbox"
                    checked={allowExploration}
                    onChange={(e) => setAllowExploration(e.target.checked)}
                    className="rounded border-slate-300"
                  />
                  Allow low-confidence exploration
                </label>
                <button
                  type="submit"
                  disabled={simRunning}
                  className="w-full inline-flex items-center justify-center gap-2 rounded-lg bg-violet-600 px-4 py-2 text-xs font-semibold text-white hover:bg-violet-700 disabled:opacity-50"
                >
                  <Play className="h-3.5 w-3.5" />
                  {simRunning ? 'Simulating...' : 'Simulate Allocation Plan'}
                </button>
              </div>
            </form>

            {/* Allocation Chart */}
            <div className="lg:col-span-2 rounded-xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h4 className="text-sm font-semibold text-slate-900">
                    {simResult ? 'Simulated Allocation Breakdown' : 'Recommended Allocation Breakdown'}
                  </h4>
                  <p className="text-xs text-slate-500">
                    Allocated: {formatUsd(allocatedSum)} | Unallocated: {formatUsd(activePlan.unallocated_budget_usd)}
                  </p>
                </div>
                <StatusBadge
                  value={activePlan.confidence?.overall_label}
                  label={`Confidence: ${activePlan.confidence?.overall_label} (${activePlan.confidence?.heuristic_score_0_to_100}/100)`}
                />
              </div>

              {allocs.length > 0 ? (
                <div className="h-56">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      data={allocs.map((a) => ({
                        name: `${a.scope_id}/${a.ad_id}`,
                        allocated: a.allocated_budget_usd,
                      }))}
                    >
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis dataKey="name" tick={{ fontSize: 11 }} />
                      <YAxis tick={{ fontSize: 11 }} />
                      <Tooltip formatter={(v) => formatUsd(v)} />
                      <Bar dataKey="allocated" name="Allocated USD" fill="#2563eb" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              ) : (
                <div className="flex h-48 items-center justify-center rounded-lg border border-dashed border-slate-200 bg-slate-50 text-xs text-slate-600 px-6 text-center">
                  $0.00 allocated to rollout. Full {formatUsd(activePlan.unallocated_budget_usd)} retained unallocated due to eligibility, safety, or evidence constraints.
                </div>
              )}
            </div>
          </div>

          {/* Placement & Limit Table */}
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            <div className="rounded-xl border border-slate-200 bg-white shadow-sm overflow-hidden">
              <div className="border-b border-slate-200 px-5 py-3.5 flex items-center justify-between">
                <h4 className="text-sm font-semibold text-slate-900">
                  Eligible Scopes & Spend Limits
                </h4>
                <ShieldCheck className="h-4 w-4 text-emerald-600" />
              </div>
              <div className="divide-y divide-slate-200 text-xs">
                {scopes.map((s) => (
                  <div key={s.scope_id} className="px-5 py-3 flex items-center justify-between">
                    <div>
                      <p className="font-mono font-semibold text-slate-800">
                        {s.scope_id} · {s.market} / {s.placement}
                      </p>
                      <p className="text-slate-500">Audience: {s.audience || '—'}</p>
                    </div>
                    <div className="text-right">
                      <StatusBadge
                        value={s.eligible ? 'PASS' : 'FAIL'}
                        label={s.eligible ? 'Eligible' : 'Ineligible'}
                      />
                      <p className="mt-1 font-mono text-slate-600">
                        Cap: {formatUsd(s.spend_limit_usd ?? s.max_spend_usd)}
                      </p>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white shadow-sm overflow-hidden">
              <div className="border-b border-slate-200 px-5 py-3.5">
                <h4 className="text-sm font-semibold text-slate-900">
                  Counterfactual Sensitivity Reasoning
                </h4>
              </div>
              <div className="divide-y divide-slate-200 text-xs">
                {(activePlan.counterfactuals || []).map((cf, idx) => (
                  <div key={idx} className="px-5 py-3 space-y-1">
                    <p className="font-semibold text-slate-900">{cf.scenario_name}</p>
                    <p className="text-slate-600">{cf.hypothetical_assumption}</p>
                    <p className="text-blue-700">{cf.impact_on_allocation}</p>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
