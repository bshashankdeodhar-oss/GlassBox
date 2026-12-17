import React from 'react';
import { BenchmarkReport } from '../types';

interface BenchmarkViewProps {
  report: BenchmarkReport | null;
  onRunBenchmark: () => void;
  onOpenTrace: (sessionId: string) => void;
  isLoading: boolean;
}
const policies = ['recent_history', 'managed'];
const label = (policy: string) => policy === 'managed' ? 'Managed memory' : 'History baseline';

export const BenchmarkView: React.FC<BenchmarkViewProps> = ({ report, onRunBenchmark, onOpenTrace, isLoading }) => {
  const totals = policies.map(policy => {
    let cumulative = 0;
    return (report?.turns || []).map(turn => {
      cumulative += turn.outcomes[policy]?.total_tokens || 0;
      return cumulative;
    });
  });
  const maximum = Math.max(1, ...totals.flat());
  return (
    <div className="space-y-4 w-full pb-12">
      <div className="liquid-glass rounded-2xl p-6 space-y-3">
        <h2 className="text-2xl font-serif-instrument">20-turn agent evaluation</h2>
        <p className="text-sm text-white/70">
          Runs both policies through the actual agent with the same model, seeded fictional evidence,
          and context budget. Measures delayed recall, corrected facts, calculations, and unknown answers.
          This makes about 140 paid model calls. Default pacing can take 15 minutes or longer.
        </p>
        <button disabled={isLoading} onClick={onRunBenchmark} className="btn-square px-4 py-2 text-sm disabled:opacity-40">
          {isLoading ? 'Evaluation running…' : 'Run live benchmark'}
        </button>
        {report && <div className="text-xs mono space-y-2">
          <p>{report.status.toUpperCase()} · {report.completed_evaluations}/40 evaluations · {report.execution_mode}</p>
          <progress className="w-full" max={40} value={report.completed_evaluations} />
          <p>{report.model} · budget {report.budget_limit} · dataset {report.dataset_version} · seed {report.seed} · pacing {report.min_call_interval_seconds}s</p>
          {report.error && <p role="alert" className="text-rose-300">{report.error}</p>}
        </div>}
      </div>
      {report && <>
        <div className="liquid-glass rounded-2xl p-5 text-sm space-y-2">
          {report.comparison_valid ? <>
            <p>Measured total-token savings: <strong>{report.token_savings_percent}%</strong></p>
            <p>List-price cost difference: <strong>${report.cost_savings_usd?.toFixed(6)}</strong></p>
            <p>Quality and recall preserved against baseline: <strong>{report.quality_preserved ? 'Yes' : 'No'}</strong></p>
          </> : <p className="text-amber-300">Savings comparison unavailable: both policies must complete with provider-measured usage and no fallbacks. Offline tests are not live evidence.</p>}
          <p className="text-white/60 text-xs">Negative savings mean the managed policy used more. Accuracy scores measure this dataset’s field rubric and JSON schema, not general language quality.</p>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {policies.map(policy => {
            const s = report.summaries[policy];
            return <div key={policy} className="liquid-glass rounded-2xl p-5 space-y-2 text-sm">
              <h3 className="font-bold">{label(policy)}</h3>
              <p className="text-xs text-white/60">{report.policy_definitions?.[policy]}</p>
              {s ? <>
                <p>Answer accuracy: <strong>{s.answer_accuracy_pct}%</strong> ({s.passed_checks}/{s.total_checks} checks)</p>
                <p>Delayed recall: <strong>{s.recall_accuracy_pct}%</strong> ({s.recall_passed}/{s.recall_checks} facts)</p>
                <p>Successful turns: {s.successful_turns}/20 · model calls: {s.model_calls}</p>
                <p>Tokens: {s.total_tokens.toLocaleString()} ({s.prompt_tokens.toLocaleString()} in / {s.completion_tokens.toLocaleString()} out)</p>
                <p>List-price cost: ${s.cost_usd.toFixed(6)} · elapsed: {(s.latency_ms/1000).toFixed(1)}s</p>
              </> : <p>Waiting for first evaluation…</p>}
            </div>;
          })}
        </div>
        {maximum > 1 && <div className="liquid-glass rounded-2xl p-6">
          <p className="text-xs mono mb-3">Cumulative recorded tokens across all model calls, including memory extraction</p>
          <svg viewBox="0 0 700 180" className="w-full h-48" role="img" aria-label="Cumulative token usage for baseline and managed policies">
            {totals.map((values, index) => <polyline key={index} fill="none" stroke={index ? '#52a8ff' : '#f43f5e'} strokeWidth="2.5"
              points={values.map((value, i) => `${i/19*700},${180-value/maximum*180}`).join(' ')} />)}
          </svg>
          <p className="text-xs"><span className="text-rose-400">History baseline</span> · <span className="text-blue-400">Managed memory</span></p>
        </div>}
        <div className="liquid-glass rounded-2xl p-5 space-y-3">
          <h3 className="font-bold">Turn evidence and scoring</h3>
          {report.turns.map(turn => <details key={turn.turn_number} className="border-b border-white/10 pb-3">
            <summary className="cursor-pointer text-sm">#{turn.turn_number} · {turn.topic}{turn.recall ? ' · RECALL' : ''} · {policies.map(p => `${label(p)}: ${turn.outcomes[p]?.status || 'pending'}`).join(' / ')}</summary>
            <p className="text-xs my-3 whitespace-pre-wrap">{turn.user_query}</p>
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              {policies.map(policy => {
                const o = turn.outcomes[policy];
                if (!o) return <p key={policy} className="text-xs">{label(policy)}: pending</p>;
                return <div key={policy} className="bg-black/50 rounded-xl p-3 text-xs space-y-2">
                  <p className="font-bold">{label(policy)} · {o.status} · usage {o.usage_valid ? 'verified' : 'incomplete'}</p>
                  {o.error && <p className="text-rose-300">{o.error}</p>}
                  <pre className="whitespace-pre-wrap break-words">{o.answer || '(No answer)'}</pre>
                  <p>{o.total_tokens} tokens · ${o.cost_usd.toFixed(6)} · peak input {o.peak_input_tokens} · {o.omitted_items} budget omissions</p>
                  <button className="btn-square-outline px-2 py-1" onClick={() => onOpenTrace(o.session_id)}>Inspect execution trace</button>
                  {o.checks.map(check => <div key={check.field} className={check.passed ? 'text-green-300' : 'text-rose-300'}>
                    {check.passed ? 'PASS' : 'FAIL'} {check.field}: expected {JSON.stringify(check.expected)}, got {JSON.stringify(check.actual)}
                    {!check.passed && <span> — {check.reason}</span>}
                  </div>)}
                </div>;
              })}
            </div>
          </details>)}
        </div>
      </>}
    </div>
  );
};
