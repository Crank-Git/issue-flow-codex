#!/usr/bin/env python3
"""Compare two saved eval result files without starting Codex."""

import argparse
import json
import sys

import run_evals


def main(argv=None):
    parser = argparse.ArgumentParser(description="Compare matched baseline and candidate eval results.")
    parser.add_argument("baseline", help="baseline results.json")
    parser.add_argument("candidate", help="candidate results.json")
    parser.add_argument("--quota-limit", type=float, default=3.0, help="combined quota limit in percent")
    args = parser.parse_args(argv)
    try:
        with open(args.baseline, encoding="utf-8") as handle:
            baseline = json.load(handle)
        with open(args.candidate, encoding="utf-8") as handle:
            candidate = json.load(handle)
    except (OSError, ValueError) as error:
        print(f"compare_evals.py: cannot read result file: {error}", file=sys.stderr)
        return 2
    comparison = run_evals.compare_results(baseline, candidate, quota_limit=args.quota_limit)
    print(json.dumps(comparison, indent=2))
    return 0 if comparison["decision"] == "adopt" else 1


if __name__ == "__main__":
    sys.exit(main())
