"""Run paired live evaluations, e.g. --seeds 42 43 44 --model gemini-3.5-flash-lite."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import uuid
from engine.benchmark import BenchmarkRunner, global_benchmark_store, ALL_POLICIES
from engine.tracer import global_tracer, get_pricing
from engine.persistence import replace_file


def summarize(reports):
    valid = [r for r in reports if r.comparison_valid]
    result = {'requested_seeds': [r.seed for r in reports], 'valid_seeds': [r.seed for r in valid],
              'all_valid': len(valid) == len(reports) and bool(reports), 'policies': {}}
    if not result['all_valid']:
        return result
    for policy in reports[0].policies:
        samples = [r.summaries[policy] for r in reports]
        total_checks = sum(s.total_checks for s in samples)
        recall_checks = sum(s.recall_checks for s in samples)
        result['policies'][policy] = {
            'recall_pct': 100*sum(s.recall_passed for s in samples)/recall_checks,
            'answer_pct': 100*sum(s.passed_checks for s in samples)/total_checks,
            'mean_tokens': sum(s.total_tokens for s in samples)/len(samples),
            'mean_cost_usd': sum(s.cost_usd for s in samples)/len(samples),
            'mean_calls': sum(s.model_calls for s in samples)/len(samples),
            'provider_retries': sum(s.provider_retries for s in samples),
            'mean_memory_updates': sum(s.memory_updates for s in samples)/len(samples),
            'recall_range': [min(s.recall_accuracy_pct for s in samples), max(s.recall_accuracy_pct for s in samples)],
            'answer_range': [min(s.answer_accuracy_pct for s in samples), max(s.answer_accuracy_pct for s in samples)]}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--seed', type=int)
    group.add_argument('--seeds', nargs='+', type=int)
    parser.add_argument('--model', default='gemini-3.6-flash')
    parser.add_argument('--interval', type=float, default=None)
    parser.add_argument('--policies', nargs='+', choices=ALL_POLICIES, default=list(ALL_POLICIES))
    args = parser.parse_args()
    seeds = args.seeds or ([args.seed] if args.seed is not None else [42])
    if len(seeds) != len(set(seeds)):
        parser.error('Seeds must be distinct')
    get_pricing(args.model)
    runner = BenchmarkRunner(global_tracer, global_benchmark_store, min_call_interval_seconds=args.interval)
    suite_id = 'suite_' + uuid.uuid4().hex[:12]
    directory = Path(__file__).resolve().parent / 'benchmark_suites'
    directory.mkdir(exist_ok=True)
    reports = []
    def save():
        data = {'suite_id': suite_id, 'model': args.model, 'planned_seeds': seeds,
                'pricing': get_pricing(args.model), 'updated_at': datetime.now(timezone.utc).isoformat(),
                'reports': [r.benchmark_id for r in reports], 'summary': summarize(reports)}
        data['summary']['all_valid'] &= len(reports) == len(seeds)
        if not data['summary']['all_valid']:
            data['summary']['policies'] = {}
        temporary = directory / f'{suite_id}.tmp'
        temporary.write_text(json.dumps(data, indent=2), encoding='utf-8')
        replace_file(temporary, directory / f'{suite_id}.json')
    print(f'Suite {suite_id}; model={args.model}; seeds={seeds}; policies={args.policies}', flush=True)
    save()
    for seed in seeds:
        report = runner.create(seed=seed, model=args.model, policies=args.policies)
        print(f'Seed {seed}: {report.benchmark_id}', flush=True)
        def progress(r, turn, outcome):
            print(f'seed={r.seed} {r.completed_evaluations}/{20*len(r.policies)} turn={turn.turn_number} '
                  f'{outcome.policy}: {outcome.status}; tokens={outcome.total_tokens}; '
                  f'checks={sum(c.passed for c in outcome.checks)}/{len(outcome.checks)}; '
                  f'memory_updates={outcome.memory_updates}', flush=True)
        reports.append(runner.run(report, progress=progress))
        save()
        print(f'Seed {seed} finished: valid={report.comparison_valid}', flush=True)
    print(json.dumps(summarize(reports), indent=2), flush=True)
    print(f'Suite report: {directory / (suite_id+".json")}', flush=True)
    return 0 if all(r.comparison_valid for r in reports) else 1


if __name__ == '__main__':
    raise SystemExit(main())
