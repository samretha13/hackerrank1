import React, { useEffect, useState } from 'react';
import { Bot, Send, Sparkles, Wrench } from 'lucide-react';
import { EvidenceList } from '../components/EvidenceList';
import { useApiData } from '../hooks/useApiData';
import { api } from '../services/api';

const SUGGESTED_QUESTIONS = [
  'Which ads should receive more budget?',
  'Why was this campaign left partially unallocated?',
  'Compare these two advertisements.',
  'Which creative should we test next?',
  'What evidence would change this decision?',
];

export function MarketingStrategist() {
  const { data: casesData } = useApiData(() => api.getCases('marketing_requests', 200), []);
  const [selectedCaseId, setSelectedCaseId] = useState('');
  const [question, setQuestion] = useState('');
  const [messages, setMessages] = useState([]);
  const [latestRefs, setLatestRefs] = useState([]);
  const [sending, setSending] = useState(false);

  const cases = casesData?.cases || [];

  useEffect(() => {
    if (!selectedCaseId && cases.length > 0) {
      setSelectedCaseId(cases[0].case_id);
    }
  }, [cases, selectedCaseId]);

  const sendQuestion = async (promptText) => {
    const q = (promptText ?? question).trim();
    if (!q || sending) return;
    setSending(true);
    const userMsg = { role: 'user', content: q };
    const nextHistory = [...messages, userMsg];
    setMessages(nextHistory);
    setQuestion('');

    try {
      const res = await api.chatStrategist({
        question: q,
        case_id: selectedCaseId || null,
        history: messages.map((m) => ({ role: m.role, content: m.content })),
      });
      setMessages([
        ...nextHistory,
        {
          role: 'assistant',
          content: res.answer,
          tools_invoked: res.tools_invoked || [],
          provider: res.provider,
          model: res.model,
        },
      ]);
      setLatestRefs(res.evidence_refs || []);
    } catch (err) {
      setMessages([
        ...nextHistory,
        { role: 'assistant', content: `Error: ${err.message}`, tools_invoked: [] },
      ]);
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
      {/* Chat Panel */}
      <div className="lg:col-span-2 rounded-xl border border-slate-200 bg-white shadow-sm flex flex-col h-[740px]">
        <div className="border-b border-slate-200 px-5 py-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-2.5">
            <Bot className="h-5 w-5 text-blue-600" />
            <div>
              <h3 className="text-sm font-semibold text-slate-900">
                LangGraph Tool-Using Marketing Strategist
              </h3>
              <p className="text-xs text-slate-500">
                Queries live campaign briefs, pre-cutoff deliveries, creatives, A/B tests, and optimizer outputs.
              </p>
            </div>
          </div>

          <select
            value={selectedCaseId}
            onChange={(e) => setSelectedCaseId(e.target.value)}
            className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-medium text-slate-800"
          >
            {cases.length === 0 ? (
              <option value="">No cases loaded</option>
            ) : (
              cases.map((c) => (
                <option key={c.case_id} value={c.case_id}>
                  {c.case_id} ({c.campaign_id || 'no campaign'})
                </option>
              ))
            )}
          </select>
        </div>

        {/* Suggested prompts */}
        <div className="border-b border-slate-100 bg-slate-50/70 px-5 py-2.5 flex flex-wrap gap-2">
          {SUGGESTED_QUESTIONS.map((q) => (
            <button
              key={q}
              onClick={() => sendQuestion(q)}
              className="rounded-full border border-slate-200 bg-white px-3 py-1 text-[11px] font-medium text-slate-700 hover:border-blue-300 hover:text-blue-700 transition-colors"
            >
              {q}
            </button>
          ))}
        </div>

        {/* Messages */}
        <div className="flex-1 overflow-y-auto p-5 space-y-4">
          {messages.length === 0 && (
            <div className="h-full flex flex-col items-center justify-center text-center text-slate-500 px-6">
              <Sparkles className="h-8 w-8 text-violet-500 mb-3" />
              <p className="text-sm font-medium text-slate-800">
                Ask AdPilot AI to inspect evidence and justify allocations
              </p>
              <p className="mt-1 text-xs max-w-md">
                Every response invokes real Python/LangGraph tools against the SQLite databases and attaches traceable evidence IDs.
              </p>
            </div>
          )}

          {messages.map((msg, idx) => (
            <div
              key={idx}
              className={`flex ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}
            >
              <div
                className={`max-w-[85%] rounded-xl px-4 py-3 text-sm ${
                  msg.role === 'user'
                    ? 'bg-blue-600 text-white'
                    : 'border border-slate-200 bg-slate-50 text-slate-900'
                }`}
              >
                <div className="whitespace-pre-wrap leading-relaxed">
                  {msg.content}
                </div>
                {msg.tools_invoked?.length > 0 && (
                  <div className="mt-3 pt-2 border-t border-slate-200 flex flex-wrap items-center gap-1.5">
                    <Wrench className="h-3 w-3 text-violet-600" />
                    {msg.tools_invoked.map((t) => (
                      <span
                        key={t}
                        className="rounded bg-violet-50 border border-violet-200 px-1.5 py-0.5 font-mono text-[10px] text-violet-700"
                      >
                        {t}
                      </span>
                    ))}
                    {msg.provider && (
                      <span className="ml-auto text-[10px] text-slate-500 font-mono">
                        {msg.provider}
                      </span>
                    )}
                  </div>
                )}
              </div>
            </div>
          ))}
          {sending && (
            <div className="text-xs text-slate-500 italic">
              Agent is invoking repository tools and optimizer...
            </div>
          )}
        </div>

        {/* Input */}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            sendQuestion();
          }}
          className="border-t border-slate-200 p-4 flex gap-2"
        >
          <input
            type="text"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Ask about ad allocations, unallocated reserves, A/B tests, or counterfactuals..."
            className="flex-1 rounded-lg border border-slate-300 px-3.5 py-2 text-sm focus:border-blue-500 focus:outline-none"
          />
          <button
            type="submit"
            disabled={sending || !question.trim()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
          >
            <Send className="h-4 w-4" />
            Send
          </button>
        </form>
      </div>

      {/* Evidence References Drawer */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm h-[740px] flex flex-col">
        <h4 className="text-sm font-semibold text-slate-900">
          Retrieved Evidence Trace
        </h4>
        <p className="text-xs text-slate-500 mt-0.5 mb-4">
          Exact database, table, and record IDs used by the agent in the latest response.
        </p>
        <div className="flex-1 overflow-y-auto pr-1">
          <EvidenceList refs={latestRefs} />
        </div>
      </div>
    </div>
  );
}
