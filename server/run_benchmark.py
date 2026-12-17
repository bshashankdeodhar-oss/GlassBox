"""Run the real benchmark explicitly: python run_benchmark.py --seed 42."""

import argparse
from engine.benchmark import BenchmarkRunner, global_benchmark_store
from engine.tracer import global_tracer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seed', type=int, default=None)
    args = parser.parse_args()
    runner = BenchmarkRunner(global_tracer, global_benchmark_store)
    report = runner.create(seed=args.seed)
    print(f'Benchmark {report.benchmark_id}; seed={report.seed}', flush=True)
    def progress(report, turn, outcome):
        print(f'{report.completed_evaluations}/40 turn {turn.turn_number} {outcome.policy}: '
              f'{outcome.status}; tokens={outcome.total_tokens}; '
              f'checks={sum(c.passed for c in outcome.checks)}/{len(outcome.checks)}', flush=True)
    report = runner.run(report, progress=progress)
    print(f'Status={report.status}; valid comparison={report.comparison_valid}; '
          f'token savings={report.token_savings_percent}', flush=True)
    print(f'Report: {global_benchmark_store.path(report.benchmark_id)}', flush=True)
    return 0 if report.comparison_valid else 1


if __name__ == '__main__':
    raise SystemExit(main())
