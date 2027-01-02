#!/usr/bin/env python3
"""Compare two saved eval result files without starting Codex."""

import argparse
import json
from pathlib import Path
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
    for label, value, path in (("baseline", baseline, args.baseline), ("candidate", candidate, args.candidate)):
        error = None
        if not isinstance(value, dict):
            error = "top level must be an object"
        elif not isinstance(value.get("records"), list):
            error = "records must be a list"
        else:
            for index, record in enumerate(value["records"]):
                if not isinstance(record, dict):
                    error = f"record {index} must be an object"
                    break
                graders = record.get("graders")
                if not isinstance(graders, list) or any(not isinstance(grader, dict) for grader in graders):
                    error = f"record {index} graders must be a list of objects"
                    break
                if "grading" in value:
                    saved = Path(path).parent / "pm-session-batch" / f"run-{index + 1}" / "record.json"
                    try:
                        if json.loads(saved.read_bytes()) != record:
                            error = f"grading record {index} differs from the result"
                            break
                    except (OSError, ValueError):
                        error = f"grading record {index} is missing or invalid"
                        break
        if error:
            print(f"compare_evals.py: invalid {label} results: {error}", file=sys.stderr)
            return 2
    comparison = run_evals.compare_results(baseline, candidate, quota_limit=args.quota_limit)
    print(json.dumps(comparison, separators=(",", ":")))
    return 0 if comparison["decision"] == "adopt" else 1


if __name__ == "__main__":
    sys.exit(main())
