import React from 'react';
import { LocalAudit } from '../types';

export const LocalReportView: React.FC<{ audit: LocalAudit }> = ({ audit }) => {
  const s = audit.report.summary;
  const download = () => {
    const url = URL.createObjectURL(new Blob([audit.markdown], { type: 'text/markdown;charset=utf-8' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = 'glassbox-local-audit.md';
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 0);
  };
  return <section aria-label="Local audit report" className="liquid-glass rounded-2xl p-4 mb-4 text-sm space-y-2">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h3 className="font-bold">Local audit report</h3>
      <button onClick={download} className="btn-square-outline px-3 py-1 text-xs">Download report (.md)</button>
    </div>
    <p>{s.model_calls} recorded model calls · {s.token_subtotal.toLocaleString()} recorded tokens · ${s.recorded_cost_subtotal_usd.toFixed(8)} recorded cost estimate</p>
    <p className="text-xs text-white/60">Token records: {s.token_records_complete ? 'complete' : 'incomplete'} · Cost records: {s.cost_records_complete ? 'complete' : 'incomplete'}. Calculated from saved evidence; no model request was made.</p>
    <details>
      <summary className="cursor-pointer">Findings ({audit.report.findings.length}) and limitations</summary>
      {audit.report.findings.map((f, i) => <p key={i} className="text-xs my-2"><strong>{f.code}</strong> at {f.reference}: {f.detail}</p>)}
      {!audit.report.findings.length && <p className="text-xs my-2">No rule violations detected in the available records.</p>}
      {audit.report.limitations.map((text, i) => <p key={i} className="text-xs text-white/60">{text}</p>)}
    </details>
  </section>;
};
