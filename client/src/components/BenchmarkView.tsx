import React from 'react';
import { BenchmarkReport } from '../types';

interface BenchmarkViewProps {
  report: BenchmarkReport | null;
  onRunBenchmark: () => void;
  onOpenTrace: (sessionId: string) => void;
  isLoading: boolean;
  generationAvailable?: boolean;
}
const colors = ['#f43f5e', '#52a8ff', '#62c073'];
const label = (policy: string) => policy === 'selective' ? 'Selective memory' : policy === 'managed' ? 'Always-update memory' : 'History baseline';

export const BenchmarkView: React.FC<BenchmarkViewProps> = ({ report, onRunBenchmark, onOpenTrace, isLoading, generationAvailable = true }) => {
  const policies = report?.policies || ['recent_history', 'managed', 'selective'];
  const evaluations = 20 * policies.length;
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
          Runs the context policies through the actual agent with the same model, seeded fictional evidence,
          and context budget. Measures delayed recall, corrected facts, calculations, and unknown answers.
          Three-policy runs use up to 220 paid generation calls per seed. Default pacing can take over 20 minutes per seed.
        </p>
        <button disabled={isLoading || !generationAvailable} onClick={onRunBenchmark} className="btn-square px-4 py-2 text-sm disabled:opacity-40">
          {isLoading ? 'Evaluation running…' : 'Run live benchmark'}
        </button>
        {report && <div className="text-xs mono space-y-2">
          <p>{report.status.toUpperCase()} · {report.completed_evaluations}/{evaluations} evaluations · {report.execution_mode}</p>
          <progress className="w-full" max={evaluations} value={report.completed_evaluations} />
          <p>{report.model} · budget {report.budget_limit} · dataset {report.dataset_version} · seed {report.seed} · pacing {report.min_call_interval_seconds}s</p>
          {report.error && <p role="alert" className="text-rose-300">{report.error}</p>}
        </div>}
      </div>
      {report && <>
        <div className="liquid-glass rounded-2xl p-5 text-sm space-y-2">
          {report.comparison_valid ? <>
            <p>{report.policies?.includes('selective') ? 'Selective' : 'Managed'} total-token savings vs baseline: <strong>{report.token_savings_percent}%</strong></p>
            <p>List-price cost difference: <strong>${report.cost_savings_usd?.toFixed(6)}</strong></p>
            <p>Quality and recall preserved against baseline: <strong>{report.quality_preserved ? 'Yes' : 'No'}</strong></p>
          </> : <p className="text-amber-300">Savings comparison unavailable: all selected policies must complete with provider-measured usage and no fallbacks. Offline tests are not live evidence.</p>}
          <p className="text-white/60 text-xs">Negative savings mean the memory policy used more. Accuracy scores measure this dataset’s field rubric and JSON schema, not general language quality.</p>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {policies.map(policy => {
            const s = report.summaries[policy];
            return <div key={policy} className="liquid-glass rounded-2xl p-5 space-y-2 text-sm">
              <h3 className="font-bold">{label(policy)}</h3>
              <p className="text-xs text-white/60">{report.policy_definitions?.[policy]}</p>
              {s ? <>
                <p>Answer accuracy: <strong>{s.answer_accuracy_pct}%</strong> ({s.passed_checks}/{s.total_checks} checks)</p>
                <p>Delayed recall: <strong>{s.recall_accuracy_pct}%</strong> ({s.recall_passed}/{s.recall_checks} facts)</p>
                <p>Successful turns: {s.successful_turns}/20 · model calls: {s.model_calls} · memory updates: {s.memory_updates ?? 0}</p>
                <p>Tokens: {s.total_tokens.toLocaleString()} ({s.prompt_tokens.toLocaleString()} in / {s.completion_tokens.toLocaleString()} out)</p>
                <p>Provider retries: {s.provider_retries || 0}</p>
                <p>List-price cost: ${s.cost_usd.toFixed(6)} · elapsed: {(s.latency_ms/1000).toFixed(1)}s</p>
              </> : <p>Waiting for first evaluation…</p>}
            </div>;
          })}
        </div>
        {maximum > 1 && <div className="liquid-glass rounded-2xl p-6">
          <p className="text-xs mono mb-3">Cumulative recorded tokens across all model calls, including memory extraction</p>
          <svg viewBox="0 0 700 180" className="w-full h-48" role="img" aria-label="Cumulative token usage for baseline and managed policies">
            {totals.map((values, index) => <polyline key={index} fill="none" stroke={colors[index]} strokeWidth="2.5"
              points={values.map((value, i) => `${i/19*700},${180-value/maximum*180}`).join(' ')} />)}
          </svg>
          <p className="text-xs">{policies.map((policy, i) => <span key={policy} style={{color: colors[i]}} className="mr-3">{label(policy)}</span>)}</p>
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
