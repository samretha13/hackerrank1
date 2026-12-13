const API_BASE = '/api';

async function request(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, options);
  if (!res.ok) {
    let message = `HTTP ${res.status}`;
    try {
      const payload = await res.json();
      message = payload.detail || JSON.stringify(payload);
    } catch {
      message = (await res.text()) || message;
    }
    throw new Error(message);
  }
  return res.json();
}

export const api = {
  getHealth: () => request('/health'),
  getFilesStatus: () => request('/files/status'),
  uploadDatasetFile: async (file) => {
    const form = new FormData();
    form.append('file', file);
    const res = await fetch(`${API_BASE}/files/upload`, {
      method: 'POST',
      body: form,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || 'Upload failed');
    }
    return res.json();
  },
  getDashboardSummary: () => request('/dashboard/summary'),
  getClients: () => request('/clients'),
  getCampaigns: (params = {}) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v) qs.set(k, v);
    });
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return request(`/campaigns${suffix}`);
  },
  getCampaignDetail: (campaignId) => request(`/campaigns/${encodeURIComponent(campaignId)}`),
  getCases: (source = 'marketing_requests', limit = 100) =>
    request(`/cases?source=${encodeURIComponent(source)}&limit=${limit}`),
  getCaseDetail: (caseId) => request(`/cases/${encodeURIComponent(caseId)}`),
  analyzeCase: (caseId, forceRefresh = false) =>
    request('/agent/analyze', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ case_id: caseId, force_refresh: forceRefresh }),
    }),
  runBatch: (source = 'marketing_requests', limit = null) =>
    request('/agent/batch', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ source, limit, write_outputs: true }),
    }),
  chatStrategist: (payload) =>
    request('/agent/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  simulateBudget: (payload) =>
    request('/optimizer/run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  getEvaluationSummary: () => request('/evaluation/summary'),
  runEvaluation: (source = 'marketing_requests', caseIds = null) =>
    request('/evaluation/run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ source, case_ids: caseIds }),
    }),
  getOutputReport: () => request('/reports/output'),
  getUsageReport: () => request('/reports/usage'),
  getDownloadUrl: (artifactName) =>
    `${API_BASE}/reports/download/${encodeURIComponent(artifactName)}`,
  getMediaUrl: (relPath) =>
    `${API_BASE}/media/${relPath.split('/').map(encodeURIComponent).join('/')}`,
};
