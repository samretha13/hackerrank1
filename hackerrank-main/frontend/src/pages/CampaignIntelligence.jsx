import React, { useEffect, useState } from 'react';
import { Filter, Layers } from 'lucide-react';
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
import { formatNumber, formatPct, formatUsd } from '../utils/formatters';

export function CampaignIntelligence() {
  const [filters, setFilters] = useState({
    client_id: '',
    market: '',
    audience: '',
    placement: '',
  });
  const [selectedCampaignId, setSelectedCampaignId] = useState('');
  const [detail, setDetail] = useState(null);
  const [loadingDetail, setLoadingDetail] = useState(false);

  const { data: campData, loading } = useApiData(
    () => api.getCampaigns(filters),
    [filters.client_id, filters.market, filters.audience, filters.placement]
  );

  const campaigns = campData?.campaigns || [];
  const allClients = [...new Set(campaigns.map((c) => c.client_id).filter(Boolean))];
  const allMarkets = [...new Set(campaigns.flatMap((c) => c.markets || []))];
  const allAudiences = [...new Set(campaigns.flatMap((c) => c.audiences || []))];
  const allPlacements = [...new Set(campaigns.flatMap((c) => c.placements || []))];

  useEffect(() => {
    if (campaigns.length > 0 && !campaigns.some((c) => c.campaign_id === selectedCampaignId)) {
      setSelectedCampaignId(campaigns[0].campaign_id);
    }
  }, [campaigns, selectedCampaignId]);

  useEffect(() => {
    if (!selectedCampaignId) {
      setDetail(null);
      return;
    }
    let cancelled = false;
    setLoadingDetail(true);
    api
      .getCampaignDetail(selectedCampaignId)
      .then((res) => {
        if (!cancelled) setDetail(res);
      })
      .catch(() => {
        if (!cancelled) setDetail(null);
      })
      .finally(() => {
        if (!cancelled) setLoadingDetail(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedCampaignId]);

  const totals = detail?.performance?.totals || {};
  const funnelData = [
    { stage: 'Impressions', count: totals.impressions || 0 },
    { stage: 'Clicks', count: totals.clicks || 0 },
    { stage: 'Starts', count: totals.starts || 0 },
    { stage: 'Confirmed', count: totals.confirmed_outcomes || 0 },
    { stage: 'Fulfilled/DL', count: totals.qualifying_outcomes || 0 },
  ];

  return (
    <div className="space-y-6">
      {/* Filters */}
      <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="flex items-center gap-2 text-xs font-semibold text-slate-700 mb-3">
          <Filter className="h-4 w-4 text-blue-600" />
          Filter Client Campaigns & Delivery Dimensions
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <select
            value={filters.client_id}
            onChange={(e) => setFilters({ ...filters, client_id: e.target.value })}
            className="rounded-lg border border-slate-200 px-3 py-2 text-xs"
          >
            <option value="">All Clients</option>
            {allClients.map((v) => (
              <option key={v} value={v}>Client {v}</option>
            ))}
          </select>
          <select
            value={filters.market}
            onChange={(e) => setFilters({ ...filters, market: e.target.value })}
            className="rounded-lg border border-slate-200 px-3 py-2 text-xs"
          >
            <option value="">All Markets</option>
            {allMarkets.map((v) => (
              <option key={v} value={v}>{v}</option>
            ))}
          </select>
          <select
            value={filters.audience}
            onChange={(e) => setFilters({ ...filters, audience: e.target.value })}
            className="rounded-lg border border-slate-200 px-3 py-2 text-xs"
          >
            <option value="">All Audiences</option>
            {allAudiences.map((v) => (
              <option key={v} value={v}>{v}</option>
            ))}
          </select>
          <select
            value={filters.placement}
            onChange={(e) => setFilters({ ...filters, placement: e.target.value })}
            className="rounded-lg border border-slate-200 px-3 py-2 text-xs"
          >
            <option value="">All Placements</option>
            {allPlacements.map((v) => (
              <option key={v} value={v}>{v}</option>
            ))}
          </select>
          <select
            value={selectedCampaignId}
            onChange={(e) => setSelectedCampaignId(e.target.value)}
            className="rounded-lg border border-blue-200 bg-blue-50/50 px-3 py-2 text-xs font-medium text-slate-900"
          >
            {campaigns.length === 0 ? (
              <option value="">No campaigns available</option>
            ) : (
              campaigns.map((c) => (
                <option key={c.campaign_id} value={c.campaign_id}>
                  {c.campaign_id} ({c.client_id})
                </option>
              ))
            )}
          </select>
        </div>
      </div>

      {loading || loadingDetail ? (
        <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
          Loading campaign performance intelligence...
        </div>
      ) : !detail ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500">
          Load a challenge dataset to inspect client campaigns, qualifying outcome funnels, and delivery dimensions.
        </div>
      ) : (
        <>
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
              <div className="flex items-center gap-2">
                <Layers className="h-4 w-4 text-blue-600" />
                <h4 className="text-sm font-semibold text-slate-900">
                  Campaign Brief & Guardrails
                </h4>
              </div>
              <dl className="space-y-2 text-xs">
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-500">Campaign ID</dt>
                  <dd className="font-mono font-medium">{detail.campaign_id}</dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-500">Primary Objective</dt>
                  <dd className="text-right font-medium text-slate-800">
                    {detail.bundle_summary?.primary_objective || '—'}
                  </dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-500">Qualifying Outcome</dt>
                  <dd className="font-mono">{detail.bundle_summary?.qualifying_outcome || '—'}</dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-500">Protected Metric Limit</dt>
                  <dd className="font-mono">
                    {detail.bundle_summary?.protected_metric_name} {'<='}{' '}
                    {detail.bundle_summary?.protected_metric_limit ?? '—'}
                  </dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-500">As-Of Cutoff</dt>
                  <dd className="font-mono">{detail.bundle_summary?.as_of || '—'}</dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-500">Post-Cutoff Excluded</dt>
                  <dd className="font-mono text-amber-700">
                    {detail.bundle_summary?.post_cutoff_excluded_count || 0} records
                  </dd>
                </div>
              </dl>
            </div>

            <div className="lg:col-span-2 rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
              <h4 className="text-sm font-semibold text-slate-900 mb-3">
                Performance Funnel (Pre-Cutoff Evidence Only)
              </h4>
              <div className="h-56">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={funnelData}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis dataKey="stage" tick={{ fontSize: 11 }} />
                    <YAxis tick={{ fontSize: 11 }} />
                    <Tooltip formatter={(v) => formatNumber(v)} />
                    <Bar dataKey="count" fill="#7c3aed" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white shadow-sm overflow-hidden">
            <div className="border-b border-slate-200 px-5 py-3.5">
              <h4 className="text-sm font-semibold text-slate-900">
                Ad & Scope Delivery Breakdown
              </h4>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 text-slate-600 uppercase text-[11px]">
                  <tr>
                    <th className="px-4 py-3">Scope / Ad</th>
                    <th className="px-4 py-3">Impressions</th>
                    <th className="px-4 py-3">CTR</th>
                    <th className="px-4 py-3">Spend</th>
                    <th className="px-4 py-3">Qualifying Outcomes</th>
                    <th className="px-4 py-3">Cost / Outcome</th>
                    <th className="px-4 py-3">Protected Metric</th>
                    <th className="px-4 py-3">Guardrail</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200">
                  {(detail.performance?.pair_metrics || []).map((row) => (
                    <tr key={`${row.scope_id}-${row.ad_id}`} className="hover:bg-slate-50">
                      <td className="px-4 py-3 font-mono font-medium">
                        {row.scope_id} · {row.ad_id}
                      </td>
                      <td className="px-4 py-3">{formatNumber(row.impressions)}</td>
                      <td className="px-4 py-3">{formatPct(row.ctr)}</td>
                      <td className="px-4 py-3">{formatUsd(row.spend_usd)}</td>
                      <td className="px-4 py-3 font-semibold">{formatNumber(row.qualifying_outcomes)}</td>
                      <td className="px-4 py-3 font-semibold text-blue-700">
                        {formatUsd(row.cost_per_confirmed_outcome_usd)}
                      </td>
                      <td className="px-4 py-3 font-mono">
                        {row.protected_metric_value ?? '—'}
                      </td>
                      <td className="px-4 py-3">
                        <StatusBadge
                          value={
                            row.protected_metric_compliant === true
                              ? 'within_limit'
                              : row.protected_metric_compliant === false
                              ? 'breaches_limit'
                              : 'insufficient'
                          }
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
