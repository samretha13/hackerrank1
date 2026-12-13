import React, { useState } from 'react';
import {
  Activity,
  AlertCircle,
  Briefcase,
  CheckCircle2,
  DollarSign,
  Layers,
  Play,
  ShieldAlert,
  Wallet,
} from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { EmptyDatasetBanner } from '../components/EmptyDatasetBanner';
import { KpiCard } from '../components/KpiCard';
import { useApiData } from '../hooks/useApiData';
import { api } from '../services/api';
import { formatNumber, formatUsd } from '../utils/formatters';

export function ExecutiveDashboard({ onNavigate }) {
  const { data, loading, error, reload } = useApiData(api.getDashboardSummary, []);
  const [runningBatch, setRunningBatch] = useState(false);
  const [batchMessage, setBatchMessage] = useState(null);

  const handleRunBatch = async () => {
    setRunningBatch(true);
    setBatchMessage(null);
    try {
      const res = await api.runBatch('marketing_requests');
      setBatchMessage(
        `Processed ${res.processed_count} requests. Valid CSV=${res.output?.validation?.valid}.`
      );
      await reload();
    } catch (err) {
      setBatchMessage(`Batch run error: ${err.message}`);
    } finally {
      setRunningBatch(false);
    }
  };

  if (loading) {
    return (
      <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
        Loading executive metrics from backend...
      </div>
    );
  }

  if (error) {
    return (
      <div className="rounded-xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-800">
        Failed to load dashboard summary: {error}
      </div>
    );
  }

  const evalSummary = data?.evaluation_summary || {
    passed: 0,
    failed: 0,
    blocked: 0,
  };
  const evalPieData = [
    { name: 'Passed', value: evalSummary.passed || 0, color: '#10b981' },
    { name: 'Failed', value: evalSummary.failed || 0, color: '#ef4444' },
    { name: 'Blocked', value: evalSummary.blocked || 0, color: '#f59e0b' },
  ].filter((d) => d.value > 0);

  const chartRows = data?.campaign_allocations_chart || [];

  return (
    <div className="space-y-6">
      {!data?.dataset_ready && (
        <EmptyDatasetBanner onNavigateReports={() => onNavigate('reports')} />
      )}

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h3 className="text-lg font-semibold text-slate-900">
            Agency Portfolio Overview
          </h3>
          <p className="text-xs text-slate-500">
            Live metrics grounded in repository databases, constrained SciPy optimization, and independent evaluation.
          </p>
        </div>
        <button
          disabled={!data?.dataset_ready || runningBatch}
          onClick={handleRunBatch}
          className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-blue-700 disabled:opacity-50"
        >
          <Play className="h-3.5 w-3.5" />
          {runningBatch ? 'Running 7-Agent Pipeline...' : 'Run Full Agent Pipeline'}
        </button>
      </div>

      {batchMessage && (
        <div className="rounded-lg border border-blue-200 bg-blue-50 px-4 py-2.5 text-xs text-blue-900">
          {batchMessage}
        </div>
      )}

      {/* KPI Grid */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard
          title="Total Clients"
          value={formatNumber(data?.total_clients)}
          subtitle={`${formatNumber(data?.total_campaigns)} campaigns tracked`}
          icon={Briefcase}
          accent="blue"
        />
        <KpiCard
          title="Requests Processed"
          value={`${formatNumber(data?.requests_processed)} / ${formatNumber(data?.total_requests)}`}
          subtitle="Scored marketing requests"
          icon={Layers}
          accent="violet"
        />
        <KpiCard
          title="Total Client Budget"
          value={formatUsd(data?.total_client_budget_usd)}
          subtitle={`Recommended spend: ${formatUsd(data?.recommended_spending_usd)}`}
          icon={DollarSign}
          accent="emerald"
        />
        <KpiCard
          title="Unallocated Reserve"
          value={formatUsd(data?.unallocated_budget_usd)}
          subtitle={`Evidence gaps flagged: ${formatNumber(data?.evidence_gaps_count)}`}
          icon={Wallet}
          accent="amber"
        />
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <KpiCard
          title="Evaluation Passed"
          value={formatNumber(evalSummary.passed || 0)}
          subtitle="Independently verified plans"
          icon={CheckCircle2}
          accent="emerald"
        />
        <KpiCard
          title="Evaluation Failed"
          value={formatNumber(evalSummary.failed || 0)}
          subtitle="Constraint or metric violations"
          icon={ShieldAlert}
          accent="rose"
        />
        <KpiCard
          title="Evaluation Blocked"
          value={formatNumber(evalSummary.blocked || 0)}
          subtitle="Insufficient or missing evidence"
          icon={AlertCircle}
          accent="amber"
        />
      </div>

      {/* Charts */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <div className="lg:col-span-2 rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="flex items-center justify-between mb-4">
            <div>
              <h4 className="text-sm font-semibold text-slate-900">
                Recommended Allocation vs Unallocated Reserve
              </h4>
              <p className="text-xs text-slate-500">
                Breakdown across processed requests (USD)
              </p>
            </div>
            <Activity className="h-4 w-4 text-blue-600" />
          </div>
          {chartRows.length > 0 ? (
            <div className="h-72">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chartRows}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis dataKey="case_id" tick={{ fontSize: 11 }} />
                  <YAxis tick={{ fontSize: 11 }} />
                  <Tooltip formatter={(val) => formatUsd(val)} />
                  <Bar
                    dataKey="allocated_usd"
                    stackId="b"
                    name="Allocated Rollout"
                    fill="#2563eb"
                    radius={[0, 0, 0, 0]}
                  />
                  <Bar
                    dataKey="unallocated_usd"
                    stackId="b"
                    name="Unallocated Reserve"
                    fill="#cbd5e1"
                    radius={[4, 4, 0, 0]}
                  />
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="flex h-72 items-center justify-center rounded-lg border border-dashed border-slate-200 bg-slate-50 text-xs text-slate-500">
              No processed cases yet. Load dataset and run the pipeline to inspect allocation distributions.
            </div>
          )}
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h4 className="text-sm font-semibold text-slate-900">
            Independent Evaluation Verdicts
          </h4>
          <p className="text-xs text-slate-500 mb-4">
            15-check Agent 7 verification summary
          </p>
          {evalPieData.length > 0 ? (
            <div className="h-72">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={evalPieData}
                    dataKey="value"
                    nameKey="name"
                    cx="50%"
                    cy="50%"
                    innerRadius={52}
                    outerRadius={82}
                    paddingAngle={3}
                  >
                    {evalPieData.map((entry) => (
                      <Cell key={entry.name} fill={entry.color} />
                    ))}
                  </Pie>
                  <Tooltip />
                </PieChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="flex h-72 items-center justify-center rounded-lg border border-dashed border-slate-200 bg-slate-50 text-xs text-slate-500 text-center px-4">
              Evaluation verdicts appear after running the independent evaluator on loaded requests.
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
