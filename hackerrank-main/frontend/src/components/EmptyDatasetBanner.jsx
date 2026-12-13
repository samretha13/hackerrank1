import React from 'react';
import { AlertTriangle, Upload } from 'lucide-react';

export function EmptyDatasetBanner({ onNavigateReports }) {
  return (
    <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-amber-950 shadow-sm">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-start gap-3">
          <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-600" />
          <div>
            <p className="text-sm font-semibold">
              Official Challenge Dataset Not Loaded
            </p>
            <p className="mt-0.5 text-xs text-amber-800">
              Place the challenge files (`marketing_requests.csv`, SQLite databases, `campaign_briefs/`, `media/`) in `dataset/` or upload a dataset bundle from Reports & Downloads. AdPilot AI never fabricates campaign metrics.
            </p>
          </div>
        </div>
        {onNavigateReports && (
          <button
            onClick={onNavigateReports}
            className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-2 text-xs font-medium text-white hover:bg-slate-800"
          >
            <Upload className="h-3.5 w-3.5" />
            Upload Dataset
          </button>
        )}
      </div>
    </div>
  );
}
