"""Run the evals against the real model.

    python -m evals                     # all cases, once each
    python -m evals --trials 3          # each case 3 times (models vary run to run)
    python -m evals --cases drafts_reply_with_approval

Each run costs real model requests (roughly 3-6 per case per trial), so on
the free tier start with one trial. A JSON report is saved in evals/results/.
"""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from atlas import config

from .cases import ALL_CASES
from .harness import run_case


def main() -> None:
    sys.stdout.reconfigure(errors="replace")  # don't crash on odd characters in model output
    parser = argparse.ArgumentParser(description="Run Atlas evals")
    parser.add_argument("--trials", type=int, default=1)
    parser.add_argument("--cases", help="comma-separated case names (default: all)")
    args = parser.parse_args()

    cases = ALL_CASES
    if args.cases:
        wanted = set(args.cases.split(","))
        cases = [c for c in ALL_CASES if c.name in wanted]
        if not cases:
            sys.exit(f"No such case. Options: {', '.join(c.name for c in ALL_CASES)}")

    model = config.MODEL or "(provider default)"
    print(f"Running {len(cases)} case(s) x {args.trials} trial(s) on {config.PROVIDER} {model}\n")

    report, checks_passed, checks_total, cases_passed, runs = [], 0, 0, 0, 0
    for case in cases:
        for trial in range(1, args.trials + 1):
            trace, results = run_case(case)
            ok = all(passed for _, passed in results)
            runs += 1
            cases_passed += ok
            checks_total += len(results)
            checks_passed += sum(passed for _, passed in results)

            print(f"{'PASS' if ok else 'FAIL'}  {case.name}  (trial {trial})")
            for description, passed in results:
                print(f"   {'ok ' if passed else 'XX '} {description}")
            if trace.error:
                print(f"   error: {trace.error}")
            print(f"   tools: {' -> '.join(trace.names()) or '(none)'}\n")

            report.append({
                "case": case.name, "trial": trial, "passed": ok,
                "checks": [{"check": d, "passed": p} for d, p in results],
                "tool_calls": [{"name": n, "args": a} for n, a in trace.calls],
                "approvals": [{"name": n, "args": a, "approved": ok_} for n, a, ok_ in trace.proposals],
                "replies": trace.replies, "error": trace.error,
            })

    print(f"Cases passed:  {cases_passed}/{runs}")
    print(f"Checks passed: {checks_passed}/{checks_total} ({100 * checks_passed // max(checks_total, 1)}%)")

    out = Path(__file__).parent / "results" / f"{datetime.now():%Y%m%d-%H%M%S}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"provider": config.PROVIDER, "model": model, "runs": report},
                              indent=2, default=str), encoding="utf-8")
    print(f"Full report: {out}")


if __name__ == "__main__":
    main()
