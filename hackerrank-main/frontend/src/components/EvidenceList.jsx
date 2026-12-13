import React from 'react';
import { Database } from 'lucide-react';

export function EvidenceList({ refs = [] }) {
  if (!refs.length) {
    return (
      <p className="text-xs text-slate-500">
        No database evidence references attached yet.
      </p>
    );
  }
  return (
    <div className="space-y-2">
      {refs.map((ref, idx) => (
        <div
          key={`${ref.source_db}-${ref.source_table}-${ref.record_id}-${idx}`}
          className="rounded-lg border border-slate-200 bg-slate-50 p-2.5 text-xs"
        >
          <div className="flex flex-wrap items-center gap-1.5 font-mono text-[11px] text-slate-700">
            <Database className="h-3.5 w-3.5 text-blue-600" />
            <span className="font-semibold">{ref.source_db}</span>
            <span>·</span>
            <span>{ref.source_table}</span>
            {ref.record_id && (
              <>
                <span>·</span>
                <span className="rounded bg-white px-1.5 py-0.5 border border-slate-200">
                  id={ref.record_id}
                </span>
              </>
            )}
            {ref.report_date && (
              <span className="ml-auto text-slate-500">{ref.report_date}</span>
            )}
          </div>
          {ref.summary && (
            <p className="mt-1 text-slate-600">{ref.summary}</p>
          )}
        </div>
      ))}
    </div>
  );
}
