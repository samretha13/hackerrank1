import React, { useState } from 'react';
import { CheckCircle2, Database, Download, Upload, XCircle } from 'lucide-react';
import { useApiData } from '../hooks/useApiData';
import { api } from '../services/api';

const DOWNLOAD_ARTIFACTS = [
  { file: 'output.csv', label: 'Final output.csv', desc: 'Strict 8-column submission plans CSV' },
  { file: 'evaluation.md', label: 'Evaluation Report (evaluation.md)', desc: 'Per-case PASS/FAIL/BLOCKED verdicts' },
  { file: 'usage_report.md', label: 'Token Usage Report (usage_report.md)', desc: 'Model calls, tokens, and cost telemetry' },
  { file: 'evaluation_summary.json', label: 'Evaluation Summary JSON', desc: 'Machine-readable compliance metrics' },
  { file: 'evaluation_results.csv', label: 'Evaluation Results CSV', desc: 'Tabular per-case check breakdown' },
  { file: 'decision_audit_log.json', label: 'Decision Audit Log', desc: 'Full agent traceability trail' },
];

export function ReportsDownloads({ onDatasetUpdated }) {
  const { data: fileStatus, reload: reloadFiles } = useApiData(api.getFilesStatus, []);
  const { data: usageData } = useApiData(api.getUsageReport, []);
  const [uploading, setUploading] = useState(false);
  const [uploadMsg, setUploadMsg] = useState(null);

  const handleUpload = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    setUploadMsg(null);
    try {
      const res = await api.uploadDatasetFile(file);
      setUploadMsg(
        `Ingested ${res.files_written?.length || 1} file(s). Dataset ready=${res.status?.dataset_ready}.`
      );
      await reloadFiles();
      if (onDatasetUpdated) onDatasetUpdated();
    } catch (err) {
      setUploadMsg(`Upload failed: ${err.message}`);
    } finally {
      setUploading(false);
      e.target.value = '';
    }
  };

  const usage = usageData?.usage || {};

  return (
    <div className="space-y-6">
      {/* Exports */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">
            Submission Reports & Audit Exports
          </h3>
          <p className="text-xs text-slate-500">
            Download generated submission artifacts, independent evaluation verdicts, and model telemetry.
          </p>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {DOWNLOAD_ARTIFACTS.map((item) => (
            <a
              key={item.file}
              href={api.getDownloadUrl(item.file)}
              download={item.file}
              className="flex items-start justify-between gap-3 rounded-lg border border-slate-200 p-3.5 hover:border-blue-300 hover:bg-blue-50/30 transition-colors"
            >
              <div>
                <p className="text-xs font-semibold text-slate-900">{item.label}</p>
                <p className="mt-0.5 text-[11px] text-slate-500">{item.desc}</p>
              </div>
              <Download className="h-4 w-4 shrink-0 text-blue-600 mt-0.5" />
            </a>
          ))}
        </div>
      </div>

      {/* Token Usage Telemetry */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <h4 className="text-sm font-semibold text-slate-900 mb-3">
          Recorded Model & Token Usage
        </h4>
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-6 text-xs">
          <div>
            <p className="text-slate-500">Provider</p>
            <p className="font-mono font-semibold text-slate-900 mt-0.5">{usage.provider || '—'}</p>
          </div>
          <div>
            <p className="text-slate-500">Model</p>
            <p className="font-mono font-semibold text-slate-900 mt-0.5">{usage.model_name || '—'}</p>
          </div>
          <div>
            <p className="text-slate-500">API Calls</p>
            <p className="font-mono font-semibold text-slate-900 mt-0.5">{usage.calls ?? 0}</p>
          </div>
          <div>
            <p className="text-slate-500">Total Tokens</p>
            <p className="font-mono font-semibold text-slate-900 mt-0.5">{usage.total_tokens ?? 'unavailable'}</p>
          </div>
          <div>
            <p className="text-slate-500">Estimated Cost</p>
            <p className="font-mono font-semibold text-slate-900 mt-0.5">{usage.estimated_cost_usd ?? 'unavailable'}</p>
          </div>
          <div>
            <p className="text-slate-500">Requests Processed</p>
            <p className="font-mono font-semibold text-slate-900 mt-0.5">{usage.requests_processed ?? 0}</p>
          </div>
        </div>
      </div>

      {/* Dataset Ingestion & Schema Inspector */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h4 className="text-sm font-semibold text-slate-900 flex items-center gap-2">
              <Database className="h-4 w-4 text-blue-600" />
              Challenge Dataset Status & Upload
            </h4>
            <p className="text-xs text-slate-500">
              Directory: <span className="font-mono">{fileStatus?.dataset_dir}</span> ({fileStatus?.present_artifacts || 0}/{fileStatus?.total_expected_artifacts || 15} present)
            </p>
          </div>
          <label className="cursor-pointer inline-flex items-center gap-2 rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white hover:bg-slate-800">
            <Upload className="h-3.5 w-3.5" />
            {uploading ? 'Uploading...' : 'Upload .zip or Dataset File'}
            <input type="file" onChange={handleUpload} className="hidden" />
          </label>
        </div>

        {uploadMsg && (
          <div className="rounded-lg border border-blue-200 bg-blue-50 px-3.5 py-2 text-xs text-blue-900">
            {uploadMsg}
          </div>
        )}

        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
          {(fileStatus?.artifacts || []).map((art) => (
            <div
              key={art.name}
              className="flex items-start gap-2.5 rounded-lg border border-slate-200 px-3 py-2.5 text-xs"
            >
              {art.present ? (
                <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600 mt-0.5" />
              ) : (
                <XCircle className="h-4 w-4 shrink-0 text-slate-300 mt-0.5" />
              )}
              <div className="min-w-0">
                <p className="font-mono font-medium text-slate-800 truncate">{art.name}</p>
                <p className="text-[11px] text-slate-500">{art.role}</p>
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
