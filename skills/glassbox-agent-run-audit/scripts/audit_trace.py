"""Offline GlassBox trace auditor. Standard library only; no sibling imports."""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def audit(trace):
    if not isinstance(trace, dict) or not isinstance(trace.get('steps'), list):
        raise ValueError('Expected a GlassBox session trace object with a steps array')
    findings, calls, tools = [], [], Counter()
    missing_steps = 0
    decisions = Counter()
    def finding(code, ref, detail):
        findings.append({'code': code, 'reference': ref, 'detail': detail})
    for si, step in enumerate(trace['steps'], 1):
        if not isinstance(step, dict):
            raise ValueError('Every step must be an object')
        ref = f'steps[{si-1}]'
        records = step.get('llm_calls', [])
        if not isinstance(records, list):
            raise ValueError('llm_calls must be an array')
        if not records and (step.get('prompt_tokens', 0) or step.get('completion_tokens', 0)):
            missing_steps += 1
            finding('legacy_usage', ref, 'Step reports tokens but has no call records; totals are incomplete.')
        decision = step.get('memory_update_decision')
        if isinstance(decision, dict):
            decisions['recorded'] += 1
            decisions['applied' if decision.get('applied') else 'reused_or_failed'] += 1
        for ci, call in enumerate(records):
            if not isinstance(call, dict):
                raise ValueError('Every model call must be an object')
            cr = f'{ref}.llm_calls[{ci}]'
            calls.append(call)
            if call.get('usage_source') != 'provider':
                finding('unverified_usage', cr, 'Usage is not explicitly marked provider-measured.')
            if call.get('is_fallback'):
                finding('fallback', cr, 'Fallback response; inspect original trace for cause.')
            cb = call.get('context_breakdown') or {}
            keys = ('total_tokens', 'reserved_output_tokens', 'safety_margin_tokens', 'budget_limit')
            if not isinstance(cb, dict) or not all(number(cb.get(k)) for k in keys) or cb.get('count_source') != 'provider':
                finding('budget_unverifiable', cr, 'Missing provider input count or complete budget reservation evidence.')
            elif cb['total_tokens'] + cb['reserved_output_tokens'] + cb['safety_margin_tokens'] > cb['budget_limit']:
                finding('budget_exceeded', cr, 'Recorded input plus output reservation and margin exceeds budget.')
        tool_records = step.get('tool_calls', [])
        if not isinstance(tool_records, list):
            raise ValueError('tool_calls must be an array')
        for tool in tool_records:
            if not isinstance(tool, dict):
                raise ValueError('Every tool call must be an object')
            # Report only a digest: tool arguments may contain secrets or instructions.
            digest = hashlib.sha256(json.dumps([tool.get('tool_name'), tool.get('tool_args')], sort_keys=True).encode()).hexdigest()[:16]
            tools[digest] += 1
            if tool.get('status') not in ('OK', 'VERIFIED_COMPACT'):
                finding('tool_status', ref, 'Tool did not record a successful status; inspect original trace.')
    token_calls = [c for c in calls if all(number(c.get(k)) for k in ('prompt_tokens', 'completion_tokens'))]
    cost_calls = [c for c in calls if all(number(c.get(k)) for k in ('input_cost_usd', 'output_cost_usd'))]
    tokens = sum(c['prompt_tokens'] + c['completion_tokens'] for c in token_calls)
    cost = sum(c['input_cost_usd'] + c['output_cost_usd'] for c in cost_calls)
    if len(token_calls) != len(calls):
        finding('missing_tokens', 'calls', 'Some calls have missing, negative, or invalid token values.')
    if len(cost_calls) != len(calls):
        finding('missing_costs', 'calls', 'Some calls lack valid recorded costs; subtotal is incomplete.')
    complete = bool(calls) and len(token_calls) == len(calls) and not missing_steps
    if complete and number(trace.get('total_tokens')) and tokens != trace['total_tokens']:
        finding('token_total_mismatch', 'session.total_tokens', 'Session total differs from sum of call usage.')
    if calls and len(cost_calls) == len(calls) and not missing_steps and number(trace.get('total_cost_usd')) and not math.isclose(cost, trace['total_cost_usd'], abs_tol=1e-8):
        finding('cost_total_mismatch', 'session.total_cost_usd', 'Session estimate differs from sum of call costs.')
    if not calls:
        finding('no_call_records', 'steps', 'No call-level usage available; zero subtotal does not mean zero cost.')
    memory = [c for c in calls if c.get('purpose') == 'memory_extraction']
    return {'schema_version': 1, 'summary': {
        'steps': len(trace['steps']), 'model_calls': len(calls),
        'token_calls_covered': len(token_calls), 'token_subtotal': tokens,
        'token_records_complete': complete,
        'cost_calls_covered': len(cost_calls), 'recorded_cost_subtotal_usd': cost,
        'cost_records_complete': bool(calls) and len(cost_calls) == len(calls) and not missing_steps,
        'memory_extraction_calls': len(memory),
        'memory_token_subtotal': sum(c['prompt_tokens'] + c['completion_tokens'] for c in memory if c in token_calls),
        'memory_decisions': dict(decisions),
        'recorded_retries': sum(max(0, c.get('generation_attempts', 1)-1) + c.get('preflight_retries', 0) for c in calls if number(c.get('generation_attempts', 1)) and number(c.get('preflight_retries', 0)))},
        'repeat_candidates': [{'request_digest': k, 'occurrences': n} for k, n in tools.items() if n > 1],
        'findings': findings,
        'limitations': ['Recorded costs are estimates, not invoices.',
            'Missing or hidden calls cannot be audited.',
            'Repeated requests do not prove waste or safe caching.',
            'Answer quality, recall, and realized savings require a separate comparison.']}


def markdown(report):
    s = report['summary']
    lines = ['# GlassBox Agent Run Audit', '',
        f"Recorded model calls: {s['model_calls']}",
        f"Token subtotal: {s['token_subtotal']} (complete records: {s['token_records_complete']})",
        f"Recorded cost subtotal: ${s['recorded_cost_subtotal_usd']:.8f} (complete records: {s['cost_records_complete']})",
        f"Memory extraction: {s['memory_extraction_calls']} calls, {s['memory_token_subtotal']} tokens",
        '', '## Findings', '']
    lines += [f"- {f['code']} at `{f['reference']}`: {f['detail']}" for f in report['findings']] or ['No rule violations detected in available records.']
    lines += ['', '## Repeated tool request candidates', '']
    lines += [f"- `{r['request_digest']}`: {r['occurrences']} occurrences; review freshness and side effects before caching." for r in report['repeat_candidates']] or ['None detected.']
    lines += ['', '## Interpretation limits', ''] + ['- ' + v for v in report['limitations']]
    return '\n'.join(lines) + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trace', type=Path)
    parser.add_argument('--output', required=True, type=Path, help='New output prefix for .json and .md reports')
    args = parser.parse_args()
    try:
        report = audit(json.loads(args.trace.read_text(encoding='utf-8-sig')))
        outputs = [(Path(str(args.output)+'.json'), json.dumps(report, indent=2)),
                   (Path(str(args.output)+'.md'), markdown(report))]
        if any(p.exists() for p, _ in outputs):
            raise ValueError('Output already exists; choose a new prefix')
        for path, content in outputs:
            with path.open('x', encoding='utf-8') as stream:
                stream.write(content)
        print('Audit reports written.')
    except (ValueError, OSError, TypeError) as exc:
        parser.exit(2, f'Audit failed: {exc}\n')


if __name__ == '__main__':
    main()
