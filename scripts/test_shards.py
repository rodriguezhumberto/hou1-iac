"""Run whole unittest modules in deterministic, duration-balanced CI shards."""

import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SECONDS = 5.0


def partition(modules, weights, count):
    """Greedily balance heavy modules first; include new modules automatically."""
    if count < 1:
        raise ValueError("Shard count must be positive")
    costs = {name: weights.get(name, DEFAULT_SECONDS) for name in modules}
    if any(isinstance(cost, bool) or not isinstance(cost, (int, float))
           or not math.isfinite(cost) or cost <= 0 for cost in costs.values()):
        raise ValueError("Module durations must be finite positive numbers")
    shards = [[] for _ in range(count)]
    totals = [0.0] * count
    for name in sorted(costs, key=lambda name: (-costs[name], name)):
        index = min(range(count), key=lambda index: (totals[index], index))
        shards[index].append(name)
        totals[index] += costs[name]
    return [sorted(shard) for shard in shards]


def group_tests(suite):
    """Keep each module's discovery order, including class fixture lifetimes."""
    groups = defaultdict(list)

    def visit(item):
        if isinstance(item, unittest.TestSuite):
            for child in item:
                visit(child)
        else:
            groups[type(item).__module__].append(item)

    visit(suite)
    return groups


class TimedResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.module_seconds = defaultdict(float)

    def startTest(self, test):
        self.started = time.monotonic()
        super().startTest(test)

    def stopTest(self, test):
        self.module_seconds[type(test).__module__] += time.monotonic() - self.started
        super().stopTest(test)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--shard', type=int, required=True, help='One-based shard number')
    parser.add_argument('--shards', type=int, default=4)
    parser.add_argument('--list', action='store_true', help='List assignments without running tests')
    args = parser.parse_args(argv)
    if not 1 <= args.shard <= args.shards:
        parser.error('Require 1 <= shard <= shards')
    # Match `python -m unittest`: some fixtures import through `tests.helpers`.
    sys.path.insert(0, str(ROOT))
    loader = unittest.TestLoader()
    groups = group_tests(loader.discover(str(ROOT / 'tests')))
    # A failed import becomes a synthetic test; never lose it during assignment.
    if loader.errors:
        parser.exit(1, '\n'.join(loader.errors))
    weights = json.loads((ROOT / '.github/test-durations.json').read_text())['module_seconds']
    modules = partition(groups, weights, args.shards)[args.shard - 1]
    if not modules:
        parser.error('Shard has no test modules')
    if args.list:
        print(json.dumps(modules))
        return 0
    suite = unittest.TestSuite(test for module in modules for test in groups[module])
    print(f'Shard {args.shard}/{args.shards}: {suite.countTestCases()} tests in '
          f'{len(modules)} modules; estimated '
          f'{sum(weights.get(module, DEFAULT_SECONDS) for module in modules):.1f}s', flush=True)
    result = unittest.TextTestRunner(verbosity=2, resultclass=TimedResult).run(suite)
    print('Module timings (seconds): ' + json.dumps(
        {module: round(seconds, 3) for module, seconds in sorted(result.module_seconds.items())}),
        flush=True)
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    raise SystemExit(main())
