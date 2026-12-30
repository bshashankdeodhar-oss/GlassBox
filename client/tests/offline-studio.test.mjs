import test from 'node:test';
import assert from 'node:assert/strict';
import { build } from 'esbuild';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../', import.meta.url));
async function bundle(contents) {
  const result = await build({ stdin: { contents, resolveDir: root, loader: 'tsx' },
    bundle: true, platform: 'node', format: 'cjs', write: false });
  const module = { exports: {} };
  new Function('require', 'module', 'exports', result.outputFiles[0].text)(createRequire(import.meta.url), module, module.exports);
  return module.exports;
}
const { loadStudioData } = await bundle("export { loadStudioData } from './src/lib/studioData';");

function fakeBackend(traces = [], available = false) {
  const calls = [];
  const fetcher = async (url, options) => {
    calls.push([url, options?.method || 'GET']);
    if (url === '/api/health') return { ok: true, json: async () => ({ generation_available: available }) };
    if (url === '/api/traces') return { ok: true, json: async () => traces };
    if (url === '/api/benchmarks/latest') return { ok: false, status: 404 };
    const trace = traces.find(t => url === `/api/traces/${t.session_id}`);
    if (trace) return { ok: true, json: async () => ({ ...trace, steps: [] }) };
    throw new Error(`Unexpected request: ${url}`);
  };
  return { calls, fetcher };
}

test('empty keyless startup makes only read requests and never starts a demo', async () => {
  const api = fakeBackend();
  const data = await loadStudioData('missing-session', api.fetcher);
  assert.equal(data.trace, null);
  assert.equal(data.benchmark, null);
  assert.equal(data.generationAvailable, false);
  assert.equal(api.calls.length, 3);
  assert.ok(api.calls.every(([, method]) => method === 'GET'));
});

test('a stale selection opens an existing saved trace without generation', async () => {
  const api = fakeBackend([{ session_id: 'saved', title: 'Saved run' }]);
  const data = await loadStudioData('deleted-session', api.fetcher);
  assert.equal(data.trace.session_id, 'saved');
  assert.ok(api.calls.every(([, method]) => method === 'GET'));
});

test('a valid previous selection is restored', async () => {
  const api = fakeBackend([{ session_id: 'newer', title: 'New' }, { session_id: 'chosen', title: 'Chosen' }], true);
  const data = await loadStudioData('chosen', api.fetcher);
  assert.equal(data.trace.session_id, 'chosen');
  assert.equal(data.generationAvailable, true);
});

const { renderControls } = await bundle(`
  import React from 'react';
  import { renderToStaticMarkup } from 'react-dom/server';
  import { Header } from './src/components/Header';
  import { InteractiveChat } from './src/components/InteractiveChat';
  import { BenchmarkView } from './src/components/BenchmarkView';
  export function renderControls(generationAvailable) {
    const noop = () => {};
    return [
      renderToStaticMarkup(<Header currentTrace={null} activeView="trace" setActiveView={noop}
        onRunClean={noop} onRunFailure={noop} onRunBenchmark={noop} onOpenSpec={noop}
        isLoading={false} generationAvailable={generationAvailable} />),
      renderToStaticMarkup(<InteractiveChat currentTrace={null} onSendMessage={noop}
        isLoading={false} generationAvailable={generationAvailable} />),
      renderToStaticMarkup(<BenchmarkView report={null} onRunBenchmark={noop} onOpenTrace={noop}
        isLoading={false} generationAvailable={generationAvailable} />),
    ];
  }
`);

test('keyless controls disable generation while keeping inspection available', () => {
  const [header, chat, benchmark] = renderControls(false);
  assert.match(header, /<button[^>]*disabled=""[^>]*>[\s\S]*?<span>Run Clean<\/span>/);
  assert.match(header, /<button[^>]*disabled=""[^>]*>[\s\S]*?<span>Failure Autopsy<\/span>/);
  assert.match(chat, /<input[^>]*placeholder="Saved-trace viewing:[^>]*disabled=""/);
  assert.match(benchmark, /<button[^>]*disabled=""[^>]*>Run live benchmark<\/button>/);
  assert.ok(header.includes('Trace &amp; Replay'));
});

test('configured controls still permit live generation', () => {
  const [header, chat, benchmark] = renderControls(true);
  assert.ok(!header.includes('disabled=""'));
  assert.ok(!benchmark.includes('disabled=""'));
  assert.ok(!/<input[^>]*disabled=""/.test(chat));
});
