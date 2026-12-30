import { BenchmarkReport, SessionTrace } from '../types';

export interface SavedTraceSummary { session_id: string; title: string }

/** Startup is read-only, including empty installations and stale selections. */
export async function loadStudioData(savedId: string | null, fetcher: typeof fetch = fetch) {
  const [healthResponse, tracesResponse, benchmarkResponse] = await Promise.all([
    fetcher('/api/health'), fetcher('/api/traces'), fetcher('/api/benchmarks/latest'),
  ]);
  if (!healthResponse.ok || !tracesResponse.ok) throw new Error('Could not load saved-trace data from the backend.');
  const health: { generation_available: boolean } = await healthResponse.json();
  const traces: SavedTraceSummary[] = await tracesResponse.json();
  const selected = traces.find(t => t.session_id === savedId) || traces[0];
  let trace: SessionTrace | null = null;
  if (selected) {
    const response = await fetcher(`/api/traces/${encodeURIComponent(selected.session_id)}`);
    if (response.ok) trace = await response.json();
    else if (response.status !== 404) throw new Error('Could not load the saved trace.');
  }
  if (!benchmarkResponse.ok && benchmarkResponse.status !== 404) throw new Error('Could not load the saved benchmark report.');
  const benchmark: BenchmarkReport | null = benchmarkResponse.ok ? await benchmarkResponse.json() : null;
  return { generationAvailable: health.generation_available === true, traces, trace, benchmark };
}
