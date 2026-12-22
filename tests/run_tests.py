"""Run the offline suite in parallel: python tests/run_tests.py [-j N]

Each test class runs in one process; the slow worker classes are split by test. The slowest units print at the end.
"""
import argparse
import io
import os
import sys
import time
import unittest
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]


def cases(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from cases(item)
        else:
            yield item


def units() -> list[tuple[str, list[str]]]:
    groups: dict[str, list[str]] = {}
    for case in cases(unittest.defaultTestLoader.discover(str(HERE), pattern="test_*.py")):
        cls = type(case)
        split = cls.__name__.endswith("WorkerTests") or cls.__module__ == "unittest.loader"
        key = case.id() if split else f"{cls.__module__}.{cls.__qualname__}"
        groups.setdefault(key, []).append(case.id())
    # Worker tests take the longest: they start first.
    return sorted(groups.items(), key=lambda g: "WorkerTests" not in g[0])


def run_unit(unit: tuple[str, list[str]]) -> dict:
    name, ids = unit
    started = time.perf_counter()
    out = io.StringIO()
    result = unittest.TextTestRunner(stream=out, verbosity=0).run(unittest.defaultTestLoader.loadTestsFromNames(ids))
    return {"name": name, "tests": result.testsRun, "failed": len(result.failures) + len(result.errors) +
            len(result.unexpectedSuccesses), "skipped": [(t.id(), why) for t, why in result.skipped],
            "text": "" if result.wasSuccessful() else out.getvalue(), "seconds": time.perf_counter() - started}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("-j", "--jobs", type=int, default=min(8, os.cpu_count() or 1))
    jobs = max(1, ap.parse_args().jobs)
    started = time.perf_counter()
    with ProcessPoolExecutor(jobs) as pool:
        rows = list(pool.map(run_unit, units()))
    for row in rows:
        if row["text"]:
            print(row["text"], file=sys.stderr)
    skipped = [s for r in rows for s in r["skipped"]]
    for test, why in skipped:
        print(f"skipped {test}: {why}", file=sys.stderr)
    for row in sorted(rows, key=lambda r: -r["seconds"])[:5]:
        print(f"{row['seconds']:6.1f}s  {row['name']}", file=sys.stderr)
    failed = sum(r["failed"] for r in rows)
    print(f"Ran {sum(r['tests'] for r in rows)} tests in {time.perf_counter() - started:.3f}s ({jobs} processes)\n\n"
          f"{f'FAILED (failures={failed}, ' if failed else 'OK ('}skipped={len(skipped)})", file=sys.stderr)
    return 1 if failed or not rows else 0


if __name__ == "__main__":
    sys.exit(main())
