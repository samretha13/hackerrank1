import React, { useEffect, useState } from 'react';
import { Film, Image as ImageIcon, AlertCircle } from 'lucide-react';
import { StatusBadge } from '../components/StatusBadge';
import { useApiData } from '../hooks/useApiData';
import { api } from '../services/api';

export function CreativeIntelligence() {
  const { data: casesData } = useApiData(() => api.getCases('marketing_requests', 200), []);
  const [selectedCaseId, setSelectedCaseId] = useState('');
  const [caseDetail, setCaseDetail] = useState(null);
  const [loading, setLoading] = useState(false);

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
    api
      .getCaseDetail(selectedCaseId)
      .then((res) => {
        if (!cancelled) setCaseDetail(res);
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

  const creatives = caseDetail?.creatives?.creatives || [];
  const warnings = caseDetail?.creatives?.inspection_warnings || [];
  const recs = caseDetail?.plan?.creative_recommendations || [];
  const comparisons = caseDetail?.plan?.comparisons || [];

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">
            Creative Asset Inspection & Version Intelligence
          </h3>
          <p className="text-xs text-slate-500">
            Real image & video previews from `dataset/media/`, video segment timestamps, A/B comparisons, and actionable briefs.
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
                {c.case_id} ({c.campaign_id || 'campaign'})
              </option>
            ))
          )}
        </select>
      </div>

      {loading ? (
        <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
          Inspecting creative assets...
        </div>
      ) : creatives.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500">
          No creative assets available for this view. Upload the official dataset to inspect real media assets.
        </div>
      ) : (
        <>
          {warnings.length > 0 && (
            <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs text-amber-900 space-y-1">
              {warnings.map((w, i) => (
                <div key={i} className="flex items-center gap-2">
                  <AlertCircle className="h-4 w-4 shrink-0 text-amber-600" />
                  <span>{w}</span>
                </div>
              ))}
            </div>
          )}

          {/* Creative Cards */}
          <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
            {creatives.map((c) => {
              const kind = c.media_inspection?.asset_kind;
              const mediaUrl =
                c.media_available_on_disk && c.media_relative_path
                  ? api.getMediaUrl(c.media_relative_path)
                  : null;
              return (
                <div
                  key={`${c.ad_id}-${c.creative_id}`}
                  className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm space-y-4"
                >
                  <div className="flex items-center justify-between">
                    <div>
                      <span className="font-mono text-xs font-semibold text-blue-700">
                        {c.ad_id} · {c.creative_id}
                      </span>
                      <p className="text-xs text-slate-500">
                        Version: {c.creative_version} | Copy Language: {c.ad_copy_language}
                      </p>
                    </div>
                    <StatusBadge value={c.media_available_on_disk ? 'high' : 'low'} label={c.media_available_on_disk ? 'Media Verified' : 'Copy Only'} />
                  </div>

                  {/* Real Media Preview ONLY when present on disk */}
                  {mediaUrl && kind === 'image' ? (
                    <img
                      src={mediaUrl}
                      alt={c.headline || c.ad_id}
                      className="w-full h-48 object-contain rounded-lg border border-slate-200 bg-slate-100"
                    />
                  ) : mediaUrl && kind === 'video' ? (
                    <video
                      src={mediaUrl}
                      controls
                      className="w-full h-48 rounded-lg border border-slate-200 bg-black"
                    />
                  ) : (
                    <div className="flex h-32 flex-col items-center justify-center rounded-lg border border-dashed border-slate-200 bg-slate-50 text-xs text-slate-500">
                      {c.asset_type === 'video' ? (
                        <Film className="h-5 w-5 mb-1 text-slate-400" />
                      ) : (
                        <ImageIcon className="h-5 w-5 mb-1 text-slate-400" />
                      )}
                      <span>Media preview unavailable on disk ({c.raw_media_path || 'no path'})</span>
                    </div>
                  )}

                  <div className="space-y-1.5 text-xs">
                    <p><span className="font-semibold text-slate-700">Headline:</span> {c.headline || '—'}</p>
                    <p><span className="font-semibold text-slate-700">Body Copy:</span> {c.body_copy || '—'}</p>
                    <p><span className="font-semibold text-slate-700">Offer:</span> {c.offer || '—'}</p>
                    <p><span className="font-semibold text-slate-700">CTA:</span> {c.cta || '—'}</p>
                  </div>

                  {c.video_segments?.length > 0 && (
                    <div className="border-t border-slate-100 pt-3">
                      <p className="text-xs font-semibold text-slate-800 mb-2">
                        Video Segment Metrics
                      </p>
                      <div className="space-y-1">
                        {c.video_segments.map((s, idx) => (
                          <div key={idx} className="flex items-center justify-between text-[11px] bg-slate-50 rounded px-2.5 py-1.5">
                            <span className="font-mono text-slate-700">
                              {s.timestamp_range} · {s.scene_description}
                            </span>
                            <span className="text-slate-600">
                              retention={s.retention_rate ?? '—'} | drop={s.drop_off_rate ?? '—'}
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
          </div>

          {/* Creative Recommendations & Briefs */}
          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
            <h4 className="text-sm font-semibold text-slate-900">
              Creative Recommendations & Actionable Briefs
            </h4>
            <div className="space-y-3">
              {recs.map((r, i) => (
                <div key={i} className="rounded-lg border border-slate-200 p-4 text-xs space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="font-mono font-semibold text-slate-900">
                      {r.ad_id || r.creative_id}
                    </span>
                    <StatusBadge value={r.action} />
                  </div>
                  <p><span className="font-semibold">Keep:</span> {r.what_to_keep}</p>
                  <p><span className="font-semibold">Change:</span> {r.what_to_change}</p>
                  <p><span className="font-semibold">Why:</span> {r.why}</p>
                  <p><span className="font-semibold">Expected Impact:</span> {r.expected_primary_metric_improvement}</p>
                  {r.creative_brief && (
                    <div className="mt-2 rounded-md bg-blue-50/70 border border-blue-100 p-3 space-y-1">
                      <p className="font-semibold text-blue-900">Proposed Creative Brief</p>
                      <p>Scene: {r.creative_brief.scene}</p>
                      <p>Headline: {r.creative_brief.headline}</p>
                      <p>Message: {r.creative_brief.message}</p>
                      <p>CTA: {r.creative_brief.cta}</p>
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>

          {/* A/B Test & Cross-Dimension Comparisons */}
          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
            <h4 className="text-sm font-semibold text-slate-900">
              A/B Test Validation & Proposed Experiments
            </h4>
            {comparisons.map((cmp, idx) => (
              <div key={idx} className="rounded-lg border border-slate-200 bg-slate-50 p-3.5 text-xs space-y-1">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-mono font-semibold">
                    {cmp.comparison_id} ({cmp.comparison_type})
                  </span>
                  <div className="flex gap-1.5">
                    <StatusBadge value={cmp.status === 'proposed_future' ? 'test_new' : 'medium'} label={cmp.status} />
                    {cmp.confounded && <StatusBadge value="BLOCKED" label="Confounded" />}
                  </div>
                </div>
                <p>Arms: {cmp.control_arm} vs {cmp.variant_arm}</p>
                <p>{cmp.summary}</p>
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
