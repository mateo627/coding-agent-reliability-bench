"""Minimal external adapter: returns the buggy source unchanged.

Protocol: read one JSON object from stdin (task_id, title, prompt,
buggy_source, public_tests, seed, run_idx) and print one JSON object with
"solution" and "tests" (and optionally "tokens" and "cost_usd").

Replace the body of ``solve`` with a call to your agent CLI or model API.
The grader should classify this adapter's output as ``no_change`` with
vacuous tests, which makes it a useful smoke test for the plumbing.
"""

import json
import sys


def solve(task: dict) -> dict:
    return {
        "solution": task["buggy_source"],
        "tests": "from solution import *\n\n\ndef test_placeholder():\n    pass\n",
        "tokens": 0,
        "cost_usd": 0.0,
    }


if __name__ == "__main__":
    print(json.dumps(solve(json.load(sys.stdin))))
