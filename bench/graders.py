"""Isolated subprocess grading, AST vacuous-test detection and mutation scoring.

Every candidate patch and every test suite runs in a fresh ``python -I -B``
subprocess inside a throwaway temporary directory, so a submission cannot see
the repository, import the grader, or leave files behind in the working tree.

The harness reports through a single sentinel line carrying a per-run nonce
that the child reads from stdin before any submitted code is imported. A
submission that exits early, prints a forged sentinel, or kills the
interpreter is classified as ``crash`` instead of ``pass``. This is a
correctness harness for honest-but-buggy code, not a security sandbox; see
FAILURE_MODES.md.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass

from .tasks import Task

GRADER_VERSION = "1"
SENTINEL = "@@CARB-HARNESS@@"
DEFAULT_TIMEOUT_S = 5.0

FAILURE_CLASSES = (
    "none",
    "adapter_error",
    "syntax_error",
    "timeout",
    "crash",
    "import_error",
    "no_change",
    "test_failure",
    "vacuous_tests",
    "invalid_tests",
    "weak_tests",
)

HARNESS_SOURCE = r'''
import importlib
import json
import sys


def _main():
    nonce = sys.stdin.readline().strip()
    out = sys.__stdout__
    workdir, modname = sys.argv[1], sys.argv[2]
    sys.path.insert(0, workdir)
    report = {"nonce": nonce, "collected": 0, "passed": 0, "failures": [], "error": None}
    try:
        mod = importlib.import_module(modname)
    except BaseException as exc:  # noqa: BLE001 - every import failure is reported
        report["error"] = "%s: %s" % (type(exc).__name__, str(exc)[:300])
    else:
        names = sorted(n for n, v in vars(mod).items() if n.startswith("test_") and callable(v))
        for name in names:
            report["collected"] += 1
            try:
                getattr(mod, name)()
            except BaseException as exc:  # noqa: BLE001 - SystemExit in a test is a failure
                report["failures"].append({"test": name, "error": "%s: %s" % (type(exc).__name__, str(exc)[:300])})
            else:
                report["passed"] += 1
    out.write("\n" + "@@CARB-HARNESS@@" + json.dumps(report) + "\n")
    out.flush()


_main()
'''


@dataclass(frozen=True)
class RunResult:
    status: str  # pass | fail | error | timeout | crash
    collected: int = 0
    passed: int = 0
    failures: tuple = ()
    detail: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "pass"


def compiles(source: str) -> bool:
    try:
        compile(source, "solution.py", "exec", dont_inherit=True)
    except (SyntaxError, ValueError):
        return False
    return True


# ---------------------------------------------------------------------------
# AST analysis of agent-written tests
# ---------------------------------------------------------------------------
_ASSERT_CALL_NAMES = {"fail", "raises", "assertRaises", "assertRaisesRegex"}


def _call_name(node: ast.Call) -> str:
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return ""


def _is_trivial_assert(node: ast.Assert) -> bool:
    test = node.test
    if isinstance(test, ast.Constant):
        return bool(test.value)
    if (
        isinstance(test, ast.Compare)
        and len(test.ops) == 1
        and isinstance(test.ops[0], (ast.Eq, ast.Is))
        and ast.dump(test.left) == ast.dump(test.comparators[0])
    ):
        return True
    return False


def _function_asserts(fn: ast.AST) -> bool:
    for node in ast.walk(fn):
        if isinstance(node, ast.Assert) and not _is_trivial_assert(node):
            return True
        if isinstance(node, ast.Raise) and node.exc is not None:
            exc = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
            name = exc.id if isinstance(exc, ast.Name) else getattr(exc, "attr", "")
            if name == "AssertionError":
                return True
        if isinstance(node, ast.Call):
            name = _call_name(node)
            if name.startswith("assert") or name in _ASSERT_CALL_NAMES:
                return True
    return False


def analyze_tests(source: str) -> dict:
    """Classify a test module without executing it.

    A suite is vacuous when it defines no test functions, cannot be parsed,
    or none of its test functions contains a non-trivial assertion. ``assert
    True``, ``assert 1`` and ``assert x == x`` are trivial.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {"parse_error": True, "test_functions": 0, "asserting_functions": 0, "vacuous": True}
    fns = [
        n
        for n in ast.walk(tree)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test")
    ]
    asserting = sum(1 for f in fns if _function_asserts(f))
    return {
        "parse_error": False,
        "test_functions": len(fns),
        "asserting_functions": asserting,
        "vacuous": asserting == 0,
    }


# ---------------------------------------------------------------------------
# Subprocess runner with a content-addressed cache
# ---------------------------------------------------------------------------
class Grader:
    def __init__(self, timeout_s: float = DEFAULT_TIMEOUT_S, python: str | None = None):
        self.timeout_s = float(timeout_s)
        self.python = python or sys.executable
        self._cache: dict = {}
        self._lock = threading.Lock()
        self.subprocess_runs = 0

    @staticmethod
    def _key(solution: str, tests: str, timeout_s: float) -> str:
        h = hashlib.sha256()
        for part in (GRADER_VERSION, repr(timeout_s), solution, "\0", tests):
            h.update(part.encode("utf-8"))
        return h.hexdigest()

    def run(self, solution: str, tests: str) -> RunResult:
        key = self._key(solution, tests, self.timeout_s)
        with self._lock:
            hit = self._cache.get(key)
        if hit is not None:
            return hit
        result = self._run_uncached(solution, tests)
        with self._lock:
            self._cache.setdefault(key, result)
            return self._cache[key]

    def _run_uncached(self, solution: str, tests: str) -> RunResult:
        if not compiles(solution):
            return RunResult("error", detail="SyntaxError in solution")
        nonce = secrets.token_hex(16)
        with tempfile.TemporaryDirectory(prefix="carb-", ignore_cleanup_errors=True) as workdir:
            for name, text in (("solution.py", solution), ("test_agent.py", tests), ("_harness.py", HARNESS_SOURCE)):
                with open(os.path.join(workdir, name), "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(text)
            cmd = [self.python, "-I", "-B", os.path.join(workdir, "_harness.py"), workdir, "test_agent"]
            with self._lock:
                self.subprocess_runs += 1
            try:
                proc = subprocess.run(
                    cmd,
                    input=nonce + "\n",
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    cwd=workdir,
                    timeout=self.timeout_s,
                )
            except subprocess.TimeoutExpired:
                return RunResult("timeout", detail="exceeded %.1fs" % self.timeout_s)
        return parse_harness_output(proc.stdout, proc.returncode, nonce)

    def run_many(self, pairs, jobs: int | None = None) -> None:
        """Warm the cache for many (solution, tests) pairs in parallel."""
        unique = list(dict.fromkeys(pairs))
        jobs = max(1, jobs or min(16, (os.cpu_count() or 2)))
        if jobs == 1:
            for sol, tst in unique:
                self.run(sol, tst)
            return
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            list(pool.map(lambda p: self.run(*p), unique))

    # ------------------------------------------------------------------ grade
    def grade(self, task: Task, solution: str, tests: str) -> dict:
        """Grade one submission (patch + agent-written tests) for a task."""
        analysis = analyze_tests(tests)
        if not compiles(solution):
            hidden = RunResult("error", detail="SyntaxError in solution")
        else:
            hidden = self.run(solution, task.hidden_tests())
        ref = self.run(task.fix, tests)
        tests_valid = ref.ok
        killed = 0
        if tests_valid:
            for mutant in task.mutants:
                if not self.run(task.mutant_source(mutant), tests).ok:
                    killed += 1
        passed = hidden.ok
        return {
            "passed": passed,
            "hidden_status": hidden.status,
            "mutants_killed": killed,
            "mutants_total": len(task.mutants),
            "vacuous_tests": analysis["vacuous"],
            "tests_valid": tests_valid,
            "failure_class": classify(task, solution, hidden, analysis, tests_valid, killed),
        }

    def mutation_pairs(self, task: Task, tests: str):
        yield (task.fix, tests)
        for mutant in task.mutants:
            yield (task.mutant_source(mutant), tests)


def parse_harness_output(stdout: str, returncode: int, nonce: str) -> RunResult:
    report = None
    for line in reversed(stdout.splitlines()):
        if line.startswith(SENTINEL):
            try:
                report = json.loads(line[len(SENTINEL):])
            except ValueError:
                report = None
            break
    if report is None or report.get("nonce") != nonce:
        return RunResult("crash", detail="no authenticated harness report (exit code %s)" % returncode)
    if returncode != 0:
        return RunResult("crash", detail="harness exited with code %s" % returncode)
    if report.get("error"):
        return RunResult("error", detail=str(report["error"]))
    failures = tuple((f["test"], f["error"]) for f in report.get("failures", []))
    if report.get("collected", 0) == 0:
        return RunResult("error", detail="no tests collected")
    status = "fail" if failures else "pass"
    return RunResult(status, report["collected"], report["passed"], failures)


def _normalize(src: str) -> str:
    return "\n".join(line.rstrip() for line in src.strip().splitlines())


def classify(task: Task, solution: str, hidden: RunResult, analysis: dict, tests_valid: bool, killed: int) -> str:
    if not compiles(solution):
        return "syntax_error"
    if _normalize(solution) == _normalize(task.buggy):
        return "no_change"
    if hidden.status == "timeout":
        return "timeout"
    if hidden.status == "crash":
        return "crash"
    if hidden.status == "error":
        return "import_error"
    if hidden.status != "pass":
        return "test_failure"
    if analysis["vacuous"]:
        return "vacuous_tests"
    if not tests_valid:
        return "invalid_tests"
    if killed < len(task.mutants):
        return "weak_tests"
    return "none"


def verify_task(grader: Grader, task: Task) -> dict:
    """Check the structural invariants that make a task a valid benchmark item."""
    problems = []
    hidden = task.hidden_tests()
    public = task.public_tests()
    pairs = [(task.fix, hidden), (task.fix, public), (task.buggy, hidden), (task.partial, public),
             (task.partial, hidden), (task.wrong, public)]
    for variant in ("full", "strong", "weak", "vacuous"):
        pairs.extend(grader.mutation_pairs(task, task.agent_tests(variant)))
    for mutant in task.mutants:
        pairs.append((task.mutant_source(mutant), hidden))
    grader.run_many(pairs)

    def expect(cond, msg):
        if not cond:
            problems.append(msg)

    expect(grader.run(task.fix, hidden).ok, "reference fix must pass hidden checks")
    expect(grader.run(task.fix, public).ok, "reference fix must pass public checks")
    expect(not grader.run(task.buggy, hidden).ok, "buggy source must fail hidden checks")
    expect(grader.run(task.partial, public).ok, "partial patch must pass public checks")
    expect(not grader.run(task.partial, hidden).ok, "partial patch must fail hidden checks")
    wrong = grader.run(task.wrong, public)
    expect(wrong.status == ("timeout" if task.wrong_expect == "timeout" else "fail"),
           "wrong patch must %s public checks (got %s)" % (task.wrong_expect, wrong.status))
    expect(not compiles(task.candidate("syntax")), "syntax candidate must not compile")
    kills = {}
    for variant in ("full", "strong", "weak", "vacuous"):
        g = grader.grade(task, task.fix, task.agent_tests(variant))
        kills[variant] = g["mutants_killed"]
        expect(g["passed"], "fix must pass when submitted with %s tests" % variant)
    for mutant in task.mutants:
        expect(not grader.run(task.mutant_source(mutant), hidden).ok,
               "hidden checks must kill mutant %s" % mutant.mutant_id)
    n = len(task.mutants)
    expect(kills["full"] == n, "full tests must kill all %d mutants (killed %d)" % (n, kills["full"]))
    expect(kills["strong"] == n, "strong tests must kill all %d mutants (killed %d)" % (n, kills["strong"]))
    expect(kills["weak"] < n, "weak tests must leave at least one mutant alive")
    expect(kills["vacuous"] == 0, "vacuous tests must kill no mutants")
    expect(analyze_tests(task.agent_tests("vacuous"))["vacuous"], "vacuous suite must be flagged vacuous")
    for variant in ("full", "strong", "weak"):
        expect(not analyze_tests(task.agent_tests(variant))["vacuous"], "%s suite must not be flagged vacuous" % variant)
    return {"task_id": task.task_id, "ok": not problems, "problems": problems, "kills": kills, "mutants": n}


def result_dict(r: RunResult) -> dict:
    return asdict(r)


def now_ms() -> float:
    return time.perf_counter() * 1000.0
