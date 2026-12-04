"""Template adapter that forwards each task to an agent command of your choice.

Usage:
    AGENT_COMMAND="my-agent --non-interactive" \
        python -m bench run --agent-id my-agent --adapter python examples/adapters/command_adapter.py

The command named by AGENT_COMMAND receives a plain-text prompt on stdin and
must print the full replacement module source on stdout. Agent-written tests
are optional: set AGENT_TESTS_COMMAND to a second command that prints a test
module (functions named test_*, using plain assert) for the same prompt.
"""

import json
import os
import shlex
import subprocess
import sys

PROMPT = """You are fixing a Python module named solution.py.

Task: {prompt}

Current solution.py:
{buggy_source}

Visible tests (more hidden tests exist):
{public_tests}

Reply with ONLY the complete corrected contents of solution.py.
"""


def _call(command: str, text: str) -> str:
    proc = subprocess.run(shlex.split(command), input=text, capture_output=True, text=True, check=True)
    return proc.stdout


def main() -> None:
    task = json.load(sys.stdin)
    command = os.environ.get("AGENT_COMMAND")
    if not command:
        raise SystemExit("set AGENT_COMMAND to the agent command line")
    prompt = PROMPT.format(**task)
    solution = _call(command, prompt)
    tests_cmd = os.environ.get("AGENT_TESTS_COMMAND")
    tests = _call(tests_cmd, prompt + "\nNow reply with ONLY a test module for it.\n") if tests_cmd else ""
    print(json.dumps({"solution": solution, "tests": tests}))


if __name__ == "__main__":
    main()
