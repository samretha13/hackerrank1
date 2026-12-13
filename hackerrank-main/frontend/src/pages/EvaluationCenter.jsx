import React, { useState } from 'react';
import { CheckSquare, Play } from 'lucide-react';
import { KpiCard } from '../components/KpiCard';
import { StatusBadge } from '../components/StatusBadge';
import { useApiData } from '../hooks/useApiData';
import { api } from '../services/api';
import { formatNumber } from '../utils/formatters';

export function EvaluationCenter() {
  const { data, loading, error, reload } = useApiData(api.getEvaluationSummary, []);
  const [running, setRunning] = useState(false);
  const [selectedCase, setSelectedCase] = useState(null);

  const handleRunEval = async () => {
    setRunning(true);
    try {
      await api.runEvaluation('marketing_requests');
      await reload();
    } finally {
      setRunning(false);
    }
  };

  if (loading) {
    return (
      <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
        Loading independent evaluation summary...
      </div>
    );
  }

  if (error) {
    return (
      <div className="rounded-xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-800">
        Error loading evaluation summary: {error}
      </div>
    );
  }

  const results = data?.results || [];

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h3 className="text-lg font-semibold text-slate-900">
            Independent Evaluation Center (Agent 7)
          </h3>
          <p className="text-xs text-slate-500">
            {data?.status_message || '15 deterministic verification checks across evidence retrieval, cutoff, budget math, and safety limits.'}
          </p>
        </div>
        <button
          onClick={handleRunEval}
          disabled={!data?.dataset_ready || running}
          className="inline-flex items-center gap-2 rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
        >
          <Play className="h-3.5 w-3.5" />
          {running ? 'Evaluating Cases...' : 'Run Independent Evaluation'}
        </button>
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-4">
        <KpiCard title="Cases Evaluated" value={formatNumber(data?.evaluated_cases)} subtitle={`Total scored: ${formatNumber(data?.total_cases)}`} icon={CheckSquare} accent="blue" />
        <KpiCard title="Passed" value={formatNumber(data?.passed)} subtitle={`Evidence acc: ${data?.evidence_retrieval_accuracy_pct}%`} accent="emerald" />
        <KpiCard title="Failed" value={formatNumber(data?.failed)} subtitle={`Budget compliance: ${data?.budget_compliance_pct}%`} accent="rose" />
        <KpiCard title="Blocked" value={formatNumber(data?.blocked)} subtitle={`Protected metric: ${data?.protected_metric_compliance_pct}%`} accent="amber" />
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-5">
        {[
          ['Evidence Accuracy', `${data?.evidence_retrieval_accuracy_pct}%`],
          ['Budget Compliance', `${data?.budget_compliance_pct}%`],
          ['Protected Metric Compliance', `${data?.protected_metric_compliance_pct}%`],
          ['Creative Checks Valid', `${data?.creative_checks_valid_pct}%`],
          ['Comparison Checks Valid', `${data?.comparison_checks_valid_pct}%`],
        ].map(([label, val]) => (
          <div key={label} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <p className="text-[11px] uppercase tracking-wider text-slate-500">{label}</p>
            <p className="mt-1 text-lg font-semibold text-slate-900">{val}</p>
          </div>
        ))}
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <div className="lg:col-span-2 rounded-xl border border-slate-200 bg-white shadow-sm overflow-hidden">
          <div className="border-b border-slate-200 px-5 py-3.5">
            <h4 className="text-sm font-semibold text-slate-900">
              Individual Case Verdicts
            </h4>
          </div>
          {results.length === 0 ? (
            <div className="p-8 text-center text-xs text-slate-500">
              No case verdicts evaluated yet. Load official dataset and run evaluation.
            </div>
          ) : (
            <div className="overflow-x-auto max-h-[460px] overflow-y-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 text-slate-600 uppercase text-[11px] sticky top-0">
                  <tr>
                    <th className="px-4 py-3">Case ID</th>
                    <th className="px-4 py-3">Verdict</th>
                    <th className="px-4 py-3">Evidence</th>
                    <th className="px-4 py-3">Budget</th>
                    <th className="px-4 py-3">Protected</th>
                    <th className="px-4 py-3">Summary</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200">
                  {results.map((r) => (
                    <tr
                      key={r.case_id}
                      onClick={() => setSelectedCase(r)}
                      className="cursor-pointer hover:bg-blue-50/40"
                    >
                      <td className="px-4 py-3 font-mono font-semibold">{r.case_id}</td>
                      <td className="px-4 py-3"><StatusBadge value={r.verdict} /></td>
                      <td className="px-4 py-3">{r.evidence_retrieval_accurate ? 'OK' : 'FAIL'}</td>
                      <td className="px-4 py-3">{r.budget_compliant ? 'OK' : 'FAIL'}</td>
                      <td className="px-4 py-3">{r.protected_metric_compliant ? 'OK' : 'FAIL'}</td>
                      <td className="px-4 py-3 text-slate-600">{r.summary}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h4 className="text-sm font-semibold text-slate-900 mb-3">
            Case Check Inspector
          </h4>
          {!selectedCase ? (
            <p className="text-xs text-slate-500">
              Select a case row to inspect all 15 independent checks.
            </p>
          ) : (
            <div className="space-y-2.5 max-h-[420px] overflow-y-auto pr-1">
              <div className="flex items-center justify-between pb-2 border-b border-slate-100">
                <span className="font-mono text-xs font-bold">{selectedCase.case_id}</span>
                <StatusBadge value={selectedCase.verdict} />
              </div>
              {(selectedCase.checks || []).map((chk) => (
                <div key={chk.check_id} className="rounded-lg border border-slate-200 bg-slate-50 p-2.5 text-xs space-y-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium text-slate-800">{chk.check_name}</span>
                    <StatusBadge value={chk.status} />
                  </div>
                  <p className="text-[11px] text-slate-600">{chk.details}</p>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
