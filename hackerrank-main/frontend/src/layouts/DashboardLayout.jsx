import React, { useState } from 'react';
import {
  BarChart3,
  Bot,
  CheckSquare,
  FileDown,
  Image as ImageIcon,
  Layers,
  Menu,
  Sliders,
  Sparkles,
  X,
} from 'lucide-react';

const NAV_ITEMS = [
  { id: 'dashboard', label: 'Executive Dashboard', icon: BarChart3 },
  { id: 'strategist', label: 'AI Marketing Strategist', icon: Bot },
  { id: 'campaigns', label: 'Campaign Intelligence', icon: Layers },
  { id: 'creatives', label: 'Creative Intelligence', icon: ImageIcon },
  { id: 'optimizer', label: 'Budget Optimization', icon: Sliders },
  { id: 'evaluation', label: 'Evaluation Center', icon: CheckSquare },
  { id: 'reports', label: 'Reports & Downloads', icon: FileDown },
];

export function DashboardLayout({
  activePage,
  onNavigate,
  health,
  children,
}) {
  const [mobileOpen, setMobileOpen] = useState(false);
  const datasetReady = health?.dataset_ready;
  const activeProvider = health?.llm_status?.active_provider || 'deterministic';

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 flex">
      {/* Mobile drawer backdrop */}
      {mobileOpen && (
        <div
          className="fixed inset-0 z-40 bg-slate-900/40 lg:hidden"
          onClick={() => setMobileOpen(false)}
        />
      )}

      {/* Sidebar */}
      <aside
        className={`fixed inset-y-0 left-0 z-50 w-64 border-r border-slate-200 bg-white flex flex-col transition-transform lg:static lg:translate-x-0 ${
          mobileOpen ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <div className="flex items-center justify-between px-5 py-4 border-b border-slate-200">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-blue-600 text-white shadow-sm">
              <Sparkles className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-sm font-bold tracking-tight text-slate-900">
                AdPilot AI
              </h1>
              <p className="text-[11px] text-slate-500">
                Decision Intelligence
              </p>
            </div>
          </div>
          <button
            className="lg:hidden text-slate-500 hover:text-slate-800"
            onClick={() => setMobileOpen(false)}
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <nav className="flex-1 space-y-1 px-3 py-4">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = activePage === item.id;
            return (
              <button
                key={item.id}
                onClick={() => {
                  onNavigate(item.id);
                  setMobileOpen(false);
                }}
                className={`w-full flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-colors ${
                  active
                    ? 'bg-blue-50 text-blue-700 border border-blue-100'
                    : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                }`}
              >
                <Icon className={`h-4 w-4 ${active ? 'text-blue-600' : 'text-slate-400'}`} />
                <span>{item.label}</span>
              </button>
            );
          })}
        </nav>

        <div className="border-t border-slate-200 p-4 space-y-2 text-xs">
          <div className="flex items-center justify-between">
            <span className="text-slate-500">Dataset</span>
            <span
              className={`inline-flex items-center rounded-full px-2 py-0.5 font-medium ${
                datasetReady
                  ? 'bg-emerald-50 text-emerald-700'
                  : 'bg-amber-50 text-amber-700'
              }`}
            >
              {datasetReady ? 'Loaded' : 'Awaiting Files'}
            </span>
          </div>
          <div className="flex items-center justify-between">
            <span className="text-slate-500">Agent Engine</span>
            <span className="font-mono text-[11px] text-slate-700">
              {activeProvider}
            </span>
          </div>
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex-1 flex flex-col min-w-0">
        <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur px-4 py-3 sm:px-6 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <button
              onClick={() => setMobileOpen(true)}
              className="lg:hidden rounded-lg border border-slate-200 p-1.5 text-slate-600 hover:bg-slate-100"
            >
              <Menu className="h-5 w-5" />
            </button>
            <h2 className="text-base font-semibold text-slate-900">
              {NAV_ITEMS.find((n) => n.id === activePage)?.label || 'AdPilot AI'}
            </h2>
          </div>
          <div className="flex items-center gap-2 text-xs text-slate-500">
            <span className="hidden sm:inline">7-Agent LangGraph + SciPy Optimizer</span>
            <span className="h-2 w-2 rounded-full bg-violet-500" />
          </div>
        </header>

        <main className="flex-1 p-4 sm:p-6 max-w-7xl w-full mx-auto space-y-6">
          {children}
        </main>
      </div>
    </div>
  );
}
