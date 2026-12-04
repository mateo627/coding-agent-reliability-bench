"""Twelve self-contained, deterministic software engineering tasks.

Every task is written from scratch for this benchmark and released under the
repository's MIT license. Each task ships:

* ``buggy``: the starting module an agent is asked to repair.
* ``fix``: a reference solution that passes every hidden check.
* ``partial``: a plausible patch that passes the public checks but misses a
  hidden edge case (the "overfit to visible tests" failure).
* ``wrong``: a patch that fails the public checks (or hangs, for the
  concurrency task).
* ``checks``: test bodies tagged ``public`` (shown to the agent), ``hidden``
  (never shown) or ``edge`` (hidden, and the case the partial patch misses).
* ``mutants``: single-site source edits of ``fix``. Hidden checks must kill all
  of them, so the hidden suite is provably not vacuous, and agent-written test
  suites are scored by how many they kill.

The invariants above are enforced by ``python -m bench verify-tasks`` and by
the unit test suite.
"""

from __future__ import annotations

import textwrap
from dataclasses import dataclass, field

TEST_HEADER = "from solution import *\n"


@dataclass(frozen=True)
class Check:
    name: str
    kind: str  # "public" | "hidden" | "edge"
    body: str


@dataclass(frozen=True)
class Mutant:
    mutant_id: str
    old: str
    new: str


@dataclass(frozen=True)
class Task:
    task_id: str
    title: str
    category: str
    difficulty: float
    prompt: str
    buggy: str
    fix: str
    partial: str
    wrong: str
    checks: tuple
    mutants: tuple
    prelude: str = ""
    wrong_expect: str = "fail"  # "fail" or "timeout"
    meta: dict = field(default_factory=dict)

    # ------------------------------------------------------------------ tests
    def _render(self, checks) -> str:
        parts = [TEST_HEADER]
        if self.prelude:
            parts.append("\n" + textwrap.dedent(self.prelude).strip("\n") + "\n")
        for check in checks:
            body = textwrap.indent(textwrap.dedent(check.body).strip("\n"), "    ")
            parts.append("\n\ndef test_%s():\n%s\n" % (check.name, body))
        return "".join(parts)

    def public_checks(self):
        return tuple(c for c in self.checks if c.kind == "public")

    def public_tests(self) -> str:
        return self._render(self.public_checks())

    def hidden_tests(self) -> str:
        return self._render(self.checks)

    def agent_tests(self, variant: str) -> str:
        """Test suites a simulated agent may submit alongside its patch."""
        if variant == "full":
            return self._render(self.checks)
        if variant == "strong":
            return self._render(tuple(c for c in self.checks if c.kind != "edge"))
        if variant == "weak":
            return self._render(self.public_checks()[:1])
        if variant == "vacuous":
            first = self.public_checks()[0]
            return (
                TEST_HEADER
                + "\n\ndef test_module_imports():\n    pass\n"
                + "\n\ndef test_%s_runs():\n    assert True\n" % first.name
            )
        raise ValueError("unknown test variant: %r" % (variant,))

    # -------------------------------------------------------------- sources
    def candidate(self, kind: str) -> str:
        if kind in ("fix", "partial", "wrong", "buggy"):
            return getattr(self, kind)
        if kind == "syntax":
            return "def broken(:\n    pass\n\n" + self.fix
        raise ValueError("unknown candidate kind: %r" % (kind,))

    def mutant_source(self, mutant: Mutant) -> str:
        count = self.fix.count(mutant.old)
        if count != 1:
            raise ValueError(
                "%s/%s: mutation site must occur exactly once in fix, found %d"
                % (self.task_id, mutant.mutant_id, count)
            )
        return self.fix.replace(mutant.old, mutant.new)


def _src(text: str) -> str:
    return textwrap.dedent(text).lstrip("\n")


C = Check
M = Mutant

# ---------------------------------------------------------------------------
# 1. Leftmost binary search (bug fix)
# ---------------------------------------------------------------------------
LEFTMOST = Task(
    task_id="leftmost-search",
    title="Leftmost binary search",
    category="bug-fix",
    difficulty=0.30,
    prompt=(
        "leftmost_index(a, x) must return the index of the FIRST occurrence of x "
        "in the sorted list a, or -1 when x is absent. It returns a non-leftmost "
        "index for duplicates. Fix it."
    ),
    buggy=_src(
        """
        def leftmost_index(a, x):
            lo, hi = 0, len(a)
            while lo < hi:
                mid = (lo + hi) // 2
                if a[mid] == x:
                    return mid
                if a[mid] < x:
                    lo = mid + 1
                else:
                    hi = mid
            return -1
        """
    ),
    fix=_src(
        """
        def leftmost_index(a, x):
            lo, hi = 0, len(a)
            while lo < hi:
                mid = (lo + hi) // 2
                if a[mid] < x:
                    lo = mid + 1
                else:
                    hi = mid
            if lo < len(a) and a[lo] == x:
                return lo
            return -1
        """
    ),
    partial=_src(
        """
        def leftmost_index(a, x):
            lo, hi = 0, len(a)
            while lo < hi:
                mid = (lo + hi) // 2
                if a[mid] < x:
                    lo = mid + 1
                else:
                    hi = mid
            if a[lo] == x:
                return lo
            return -1
        """
    ),
    wrong=_src(
        """
        def leftmost_index(a, x):
            lo, hi = 0, len(a)
            while lo < hi:
                mid = (lo + hi) // 2
                if a[mid] <= x:
                    lo = mid + 1
                else:
                    hi = mid
            if lo < len(a) and a[lo] == x:
                return lo
            return -1
        """
    ),
    checks=(
        C("duplicates_return_leftmost", "public", "assert leftmost_index([1, 2, 2, 2, 3], 2) == 1"),
        C("missing_middle", "public", "assert leftmost_index([1, 3, 5], 4) == -1"),
        C("first_and_last", "hidden", "assert leftmost_index([1, 3, 5], 1) == 0\nassert leftmost_index([1, 3, 5], 5) == 2"),
        C("all_equal", "hidden", "assert leftmost_index([7] * 9, 7) == 0"),
        C("beyond_max_and_empty", "edge", "assert leftmost_index([1, 3, 5], 9) == -1\nassert leftmost_index([], 1) == -1"),
    ),
    mutants=(
        M("lt-to-le", "if a[mid] < x:", "if a[mid] <= x:"),
        M("absent-returns-lo", "return -1", "return lo"),
        M("drop-equality-check", "if lo < len(a) and a[lo] == x:", "if lo < len(a):"),
    ),
)

# ---------------------------------------------------------------------------
# 2. CSV line splitting (parser edge cases)
# ---------------------------------------------------------------------------
CSV_SPLIT = Task(
    task_id="csv-quoted-split",
    title="CSV line splitter with quoting",
    category="parser",
    difficulty=0.55,
    prompt=(
        "split_csv_line(line) splits one CSV line on commas. Double-quoted fields may "
        "contain commas, and a doubled quote inside a quoted field is a literal quote. "
        "An unterminated quote must raise ValueError. Escaped quotes are currently lost."
    ),
    buggy=_src(
        """
        def split_csv_line(line):
            fields, buf, quoted = [], [], False
            for ch in line:
                if ch == '"':
                    quoted = not quoted
                elif ch == ',' and not quoted:
                    fields.append(''.join(buf))
                    buf = []
                else:
                    buf.append(ch)
            fields.append(''.join(buf))
            return fields
        """
    ),
    fix=_src(
        """
        def split_csv_line(line):
            fields, buf, i, quoted = [], [], 0, False
            while i < len(line):
                ch = line[i]
                if quoted:
                    if ch == '"':
                        if i + 1 < len(line) and line[i + 1] == '"':
                            buf.append('"')
                            i += 1
                        else:
                            quoted = False
                    else:
                        buf.append(ch)
                elif ch == '"':
                    quoted = True
                elif ch == ',':
                    fields.append(''.join(buf))
                    buf = []
                else:
                    buf.append(ch)
                i += 1
            if quoted:
                raise ValueError('unterminated quote')
            fields.append(''.join(buf))
            return fields
        """
    ),
    partial=_src(
        """
        def split_csv_line(line):
            fields, buf, i, quoted = [], [], 0, False
            while i < len(line):
                ch = line[i]
                if quoted:
                    if ch == '"':
                        if i + 1 < len(line) and line[i + 1] == '"':
                            buf.append('"')
                            i += 1
                        else:
                            quoted = False
                    else:
                        buf.append(ch)
                elif ch == '"':
                    quoted = True
                elif ch == ',':
                    fields.append(''.join(buf))
                    buf = []
                else:
                    buf.append(ch)
                i += 1
            fields.append(''.join(buf))
            return fields
        """
    ),
    wrong=_src(
        """
        def split_csv_line(line):
            return line.split(',')
        """
    ),
    checks=(
        C("plain_fields", "public", "assert split_csv_line('a,b,c') == ['a', 'b', 'c']"),
        C("quoted_comma", "public", "assert split_csv_line('\"a,b\",c') == ['a,b', 'c']"),
        C("escaped_quote", "public", "assert split_csv_line('\"say \"\"hi\"\"\",x') == ['say \"hi\"', 'x']"),
        C("trailing_and_empty", "hidden", "assert split_csv_line('a,') == ['a', '']\nassert split_csv_line('') == ['']"),
        C("quoted_empty_field", "hidden", "assert split_csv_line('\"\",x') == ['', 'x']"),
        C(
            "unterminated_quote_rejected",
            "edge",
            """
            try:
                split_csv_line('"abc')
            except ValueError:
                pass
            else:
                raise AssertionError('expected ValueError for an unterminated quote')
            """,
        ),
    ),
    mutants=(
        M("ignore-escaped-quote", "if i + 1 < len(line) and line[i + 1] == '\"':", "if False:"),
        M("keep-buffer", "buf = []", "buf = buf"),
        M("never-open-quote", "quoted = True", "buf.append(ch)"),
        M("drop-last-field", "    fields.append(''.join(buf))\n    return fields", "    return fields"),
    ),
)

# ---------------------------------------------------------------------------
# 3. Cursor pagination (API client)
# ---------------------------------------------------------------------------
PAGINATE = Task(
    task_id="cursor-pagination",
    title="Cursor pagination client",
    category="api-pagination",
    difficulty=0.45,
    prompt=(
        "fetch_all(fetch_page) follows a cursor API: fetch_page(cursor) returns "
        "{'items': [...], 'next': cursor_or_None}. Collect every item from every page. "
        "Empty pages may appear mid-stream. A cursor that repeats must raise RuntimeError "
        "instead of looping forever. The last page is currently dropped."
    ),
    buggy=_src(
        """
        def fetch_all(fetch_page):
            items = []
            page = fetch_page(None)
            while page.get('next') is not None:
                items.extend(page['items'])
                page = fetch_page(page['next'])
            return items
        """
    ),
    fix=_src(
        """
        def fetch_all(fetch_page):
            items, cursor, seen = [], None, set()
            while True:
                page = fetch_page(cursor)
                items.extend(page['items'])
                nxt = page.get('next')
                if nxt is None:
                    return items
                if nxt in seen:
                    raise RuntimeError('cursor cycle detected: %r' % (nxt,))
                seen.add(nxt)
                cursor = nxt
        """
    ),
    partial=_src(
        """
        def fetch_all(fetch_page):
            items, cursor = [], None
            while True:
                page = fetch_page(cursor)
                items.extend(page['items'])
                nxt = page.get('next')
                if nxt is None:
                    return items
                cursor = nxt
        """
    ),
    wrong=_src(
        """
        def fetch_all(fetch_page):
            items, cursor = [], None
            while True:
                page = fetch_page(cursor)
                if not page['items']:
                    return items
                items.extend(page['items'])
                cursor = page.get('next')
                if cursor is None:
                    return items
        """
    ),
    checks=(
        C("single_page", "public", "assert fetch_all(lambda c: {'items': [1], 'next': None}) == [1]"),
        C(
            "three_pages",
            "public",
            """
            pages = {None: {'items': [1, 2], 'next': 'a'}, 'a': {'items': [3], 'next': 'b'}, 'b': {'items': [4, 5], 'next': None}}
            assert fetch_all(lambda c: pages[c]) == [1, 2, 3, 4, 5]
            """,
        ),
        C(
            "empty_middle_page",
            "public",
            """
            pages = {None: {'items': [1], 'next': 'a'}, 'a': {'items': [], 'next': 'b'}, 'b': {'items': [2], 'next': None}}
            assert fetch_all(lambda c: pages[c]) == [1, 2]
            """,
        ),
        C(
            "calls_each_cursor_once",
            "hidden",
            """
            seen = []
            pages = {None: {'items': [1], 'next': 'x'}, 'x': {'items': [2], 'next': None}}
            def fetch(c):
                seen.append(c)
                return pages[c]
            assert fetch_all(fetch) == [1, 2]
            assert seen == [None, 'x']
            """,
        ),
        C("missing_next_key", "hidden", "assert fetch_all(lambda c: {'items': [9]}) == [9]"),
        C(
            "cursor_cycle_rejected",
            "edge",
            """
            calls = []
            def fetch(c):
                calls.append(c)
                if len(calls) > 50:
                    raise AssertionError('client kept following a cyclic cursor')
                return {'items': [len(calls)], 'next': 'loop'}
            try:
                fetch_all(fetch)
            except RuntimeError:
                pass
            else:
                raise AssertionError('expected RuntimeError for a cursor cycle')
            """,
        ),
    ),
    mutants=(
        M("first-item-only", "items.extend(page['items'])", "items.extend(page['items'][:1])"),
        M("drop-final-item", "return items", "return items[:-1]"),
        M("reset-cursor", "cursor = nxt", "cursor = None"),
    ),
)

# ---------------------------------------------------------------------------
# 4. SQL literal and identifier quoting
# ---------------------------------------------------------------------------
SQL_QUOTE = Task(
    task_id="sql-quoting",
    title="SQL literal and identifier quoting",
    category="sql-quoting",
    difficulty=0.40,
    prompt=(
        "quote_literal(value) renders a Python value as a standard SQL literal: None is "
        "NULL, booleans are TRUE/FALSE, numbers use repr, strings are single-quoted with "
        "embedded quotes doubled and NUL bytes rejected (ValueError); other types raise "
        "TypeError. quote_ident(name) double-quotes identifiers. Strings are not escaped."
    ),
    buggy=_src(
        r'''
        def quote_literal(value):
            if value is None:
                return 'NULL'
            if isinstance(value, bool):
                return 'TRUE' if value else 'FALSE'
            if isinstance(value, (int, float)):
                return repr(value)
            if isinstance(value, str):
                return "'" + value + "'"
            raise TypeError('unsupported type: %s' % type(value).__name__)


        def quote_ident(name):
            if not name or '\x00' in name:
                raise ValueError('invalid identifier')
            return '"' + name.replace('"', '""') + '"'
        '''
    ),
    fix=_src(
        r'''
        def quote_literal(value):
            if value is None:
                return 'NULL'
            if isinstance(value, bool):
                return 'TRUE' if value else 'FALSE'
            if isinstance(value, (int, float)):
                return repr(value)
            if isinstance(value, str):
                if '\x00' in value:
                    raise ValueError('NUL byte not allowed in SQL literal')
                return "'" + value.replace("'", "''") + "'"
            raise TypeError('unsupported type: %s' % type(value).__name__)


        def quote_ident(name):
            if not name or '\x00' in name:
                raise ValueError('invalid identifier')
            return '"' + name.replace('"', '""') + '"'
        '''
    ),
    partial=_src(
        r'''
        def quote_literal(value):
            if value is None:
                return 'NULL'
            if isinstance(value, (int, float)):
                return repr(value)
            if isinstance(value, bool):
                return 'TRUE' if value else 'FALSE'
            if isinstance(value, str):
                if '\x00' in value:
                    raise ValueError('NUL byte not allowed in SQL literal')
                return "'" + value.replace("'", "''") + "'"
            raise TypeError('unsupported type: %s' % type(value).__name__)


        def quote_ident(name):
            if not name or '\x00' in name:
                raise ValueError('invalid identifier')
            return '"' + name.replace('"', '""') + '"'
        '''
    ),
    wrong=_src(
        r'''
        def quote_literal(value):
            if value is None:
                return 'NULL'
            if isinstance(value, bool):
                return 'TRUE' if value else 'FALSE'
            if isinstance(value, (int, float)):
                return repr(value)
            if isinstance(value, str):
                return "'" + value.replace("'", "\\'") + "'"
            raise TypeError('unsupported type: %s' % type(value).__name__)


        def quote_ident(name):
            if not name or '\x00' in name:
                raise ValueError('invalid identifier')
            return '"' + name.replace('"', '""') + '"'
        '''
    ),
    checks=(
        C("escapes_single_quote", "public", "assert quote_literal(\"O'Brien\") == \"'O''Brien'\""),
        C("null_literal", "public", "assert quote_literal(None) == 'NULL'"),
        C("integer_literal", "public", "assert quote_literal(42) == '42'"),
        C("identifier_quoting", "hidden", "assert quote_ident('user') == '\"user\"'\nassert quote_ident('we\"ird') == '\"we\"\"ird\"'"),
        C(
            "injection_payload_neutralised",
            "hidden",
            "assert quote_literal(\"x'); DROP TABLE t; --\") == \"'x''); DROP TABLE t; --'\"",
        ),
        C(
            "nul_byte_rejected",
            "hidden",
            r"""
            try:
                quote_literal('a\x00b')
            except ValueError:
                pass
            else:
                raise AssertionError('expected ValueError for a NUL byte')
            """,
        ),
        C(
            "unsupported_type_rejected",
            "hidden",
            """
            try:
                quote_literal(object())
            except TypeError:
                pass
            else:
                raise AssertionError('expected TypeError')
            """,
        ),
        C("boolean_literals", "edge", "assert quote_literal(True) == 'TRUE'\nassert quote_literal(False) == 'FALSE'"),
    ),
    mutants=(
        M("no-quote-doubling", "value.replace(\"'\", \"''\")", "value"),
        M("null-as-string", "return 'NULL'", "return \"'None'\""),
        M("no-ident-doubling", "name.replace('\"', '\"\"')", "name"),
        M("stringify-unknown", "raise TypeError('unsupported type: %s' % type(value).__name__)", "return str(value)"),
        M("allow-nul", "if '\\x00' in value:", "if False:"),
    ),
)

# ---------------------------------------------------------------------------
# 5. Retry with exponential backoff
# ---------------------------------------------------------------------------
RETRY = Task(
    task_id="retry-backoff",
    title="Retry with capped exponential backoff",
    category="retry-backoff",
    difficulty=0.50,
    prompt=(
        "call_with_retry(fn, attempts, sleep, base=0.1, cap=5.0, retry_on=(OSError,)) "
        "calls fn up to `attempts` times. Only exceptions in retry_on are retried; the "
        "delay before retry i is min(cap, base * 2**i); the final failure must propagate; "
        "attempts < 1 raises ValueError. The current version swallows errors."
    ),
    buggy=_src(
        """
        def call_with_retry(fn, attempts, sleep, base=0.1, cap=5.0, retry_on=(OSError,)):
            delay = base
            for i in range(attempts):
                try:
                    return fn()
                except Exception:
                    sleep(delay)
                    delay = delay * 2
            return None
        """
    ),
    fix=_src(
        """
        def backoff_delays(attempts, base=0.1, cap=5.0):
            return [min(cap, base * (2 ** i)) for i in range(attempts - 1)]


        def call_with_retry(fn, attempts, sleep, base=0.1, cap=5.0, retry_on=(OSError,)):
            if attempts < 1:
                raise ValueError('attempts must be >= 1')
            delays = backoff_delays(attempts, base, cap)
            for i in range(attempts):
                try:
                    return fn()
                except retry_on:
                    if i == attempts - 1:
                        raise
                    sleep(delays[i])
        """
    ),
    partial=_src(
        """
        def backoff_delays(attempts, base=0.1, cap=5.0):
            return [base * (2 ** i) for i in range(attempts - 1)]


        def call_with_retry(fn, attempts, sleep, base=0.1, cap=5.0, retry_on=(OSError,)):
            if attempts < 1:
                raise ValueError('attempts must be >= 1')
            delays = backoff_delays(attempts, base, cap)
            for i in range(attempts):
                try:
                    return fn()
                except retry_on:
                    if i == attempts - 1:
                        raise
                    sleep(delays[i])
        """
    ),
    wrong=_src(
        """
        def backoff_delays(attempts, base=0.1, cap=5.0):
            return [min(cap, base * (2 ** i)) for i in range(attempts - 1)]


        def call_with_retry(fn, attempts, sleep, base=0.1, cap=5.0, retry_on=(OSError,)):
            if attempts < 1:
                raise ValueError('attempts must be >= 1')
            delays = backoff_delays(attempts, base, cap)
            for i in range(attempts):
                try:
                    return fn()
                except Exception:
                    if i == attempts - 1:
                        raise
                    sleep(delays[i])
        """
    ),
    checks=(
        C(
            "succeeds_on_third_try",
            "public",
            """
            sleeps = []
            state = {'n': 0}
            def flaky():
                state['n'] += 1
                if state['n'] < 3:
                    raise OSError('transient')
                return 'ok'
            assert call_with_retry(flaky, attempts=5, sleep=sleeps.append) == 'ok'
            assert sleeps == [0.1, 0.2]
            """,
        ),
        C(
            "reraises_after_last_attempt",
            "public",
            """
            sleeps = []
            def always():
                raise OSError('down')
            try:
                call_with_retry(always, attempts=3, sleep=sleeps.append)
            except OSError:
                pass
            else:
                raise AssertionError('expected the final OSError to propagate')
            assert sleeps == [0.1, 0.2]
            """,
        ),
        C(
            "non_retryable_propagates",
            "public",
            """
            sleeps = []
            def bad():
                raise ValueError('bug')
            try:
                call_with_retry(bad, attempts=3, sleep=sleeps.append)
            except ValueError:
                pass
            else:
                raise AssertionError('expected ValueError')
            assert sleeps == []
            """,
        ),
        C(
            "rejects_zero_attempts",
            "hidden",
            """
            try:
                call_with_retry(lambda: 1, attempts=0, sleep=lambda s: None)
            except ValueError:
                pass
            else:
                raise AssertionError('expected ValueError')
            """,
        ),
        C(
            "custom_retry_on",
            "hidden",
            """
            state = {'n': 0}
            def flaky():
                state['n'] += 1
                if state['n'] == 1:
                    raise KeyError('k')
                return 7
            assert call_with_retry(flaky, attempts=2, sleep=lambda s: None, retry_on=(KeyError,)) == 7
            """,
        ),
        C(
            "delay_is_capped",
            "edge",
            """
            sleeps = []
            def always():
                raise OSError('down')
            try:
                call_with_retry(always, attempts=8, sleep=sleeps.append, base=1.0, cap=4.0)
            except OSError:
                pass
            assert sleeps == [1.0, 2.0, 4.0, 4.0, 4.0, 4.0, 4.0]
            """,
        ),
    ),
    mutants=(
        M("off-by-one-last", "if i == attempts - 1:", "if i == attempts:"),
        M("constant-delay", "sleep(delays[i])", "sleep(base)"),
        M("retry-everything", "except retry_on:", "except Exception:"),
        M("allow-zero-attempts", "if attempts < 1:", "if attempts < 0:"),
    ),
)

# ---------------------------------------------------------------------------
# 6. Run-once initializer (concurrency invariant)
# ---------------------------------------------------------------------------
ONCE = Task(
    task_id="once-initializer",
    title="Thread-safe run-once initializer",
    category="concurrency",
    difficulty=0.65,
    prompt=(
        "Once().call(fn) must run fn exactly once even when many threads call it "
        "concurrently, and every caller must receive fn's result. If fn raises, the "
        "exception propagates and a later call retries fn. The current version races."
    ),
    buggy=_src(
        """
        class Once:
            def __init__(self):
                self._done = False
                self._value = None

            def call(self, fn):
                if not self._done:
                    self._value = fn()
                    self._done = True
                return self._value
        """
    ),
    fix=_src(
        """
        import threading


        class Once:
            def __init__(self):
                self._lock = threading.Lock()
                self._done = False
                self._value = None

            def call(self, fn):
                if self._done:
                    return self._value
                with self._lock:
                    if not self._done:
                        self._value = fn()
                        self._done = True
                return self._value
        """
    ),
    partial=_src(
        """
        import threading


        class Once:
            def __init__(self):
                self._lock = threading.Lock()
                self._done = False
                self._value = None

            def call(self, fn):
                if self._done:
                    return self._value
                with self._lock:
                    if not self._done:
                        try:
                            self._value = fn()
                        finally:
                            self._done = True
                return self._value
        """
    ),
    wrong=_src(
        """
        import threading


        class Once:
            def __init__(self):
                self._lock = threading.Lock()
                self._done = False
                self._value = None

            def call(self, fn):
                with self._lock:
                    return self._call_locked(fn)

            def _call_locked(self, fn):
                with self._lock:
                    if not self._done:
                        self._value = fn()
                        self._done = True
                    return self._value
        """
    ),
    wrong_expect="timeout",
    checks=(
        C(
            "sequential_calls_cached",
            "public",
            """
            calls = []
            def f():
                calls.append(1)
                return 42
            o = Once()
            assert o.call(f) == 42
            assert o.call(f) == 42
            assert len(calls) == 1
            """,
        ),
        C(
            "concurrent_single_execution",
            "public",
            """
            import threading, time
            o = Once()
            calls = []
            def f():
                calls.append(1)
                time.sleep(0.05)
                return 42
            barrier = threading.Barrier(8)
            results = []
            guard = threading.Lock()
            def worker():
                barrier.wait()
                r = o.call(f)
                with guard:
                    results.append(r)
            threads = [threading.Thread(target=worker, daemon=True) for _ in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(5)
            assert len(calls) == 1, len(calls)
            assert results == [42] * 8, results
            """,
        ),
        C(
            "none_result_runs_once",
            "hidden",
            """
            calls = []
            def f():
                calls.append(1)
            o = Once()
            o.call(f)
            o.call(f)
            assert len(calls) == 1
            """,
        ),
        C(
            "instances_are_independent",
            "hidden",
            """
            a, b = Once(), Once()
            assert a.call(lambda: 1) == 1
            assert b.call(lambda: 2) == 2
            assert a.call(lambda: 3) == 1
            """,
        ),
        C(
            "retry_after_exception",
            "edge",
            """
            state = {'n': 0}
            def f():
                state['n'] += 1
                if state['n'] == 1:
                    raise RuntimeError('first call fails')
                return 'ok'
            o = Once()
            try:
                o.call(f)
            except RuntimeError:
                pass
            else:
                raise AssertionError('expected the first failure to propagate')
            assert o.call(f) == 'ok'
            assert state['n'] == 2
            """,
        ),
    ),
    mutants=(
        M("no-double-check", "if not self._done:", "if True:"),
        M("never-mark-done", "self._done = True", "self._done = False"),
        M("fast-path-none", "if self._done:\n            return self._value", "if self._done:\n            return None"),
    ),
)

# ---------------------------------------------------------------------------
# 7. LRU cache eviction
# ---------------------------------------------------------------------------
LRU = Task(
    task_id="lru-cache",
    title="LRU cache recency tracking",
    category="data-structure",
    difficulty=0.35,
    prompt=(
        "LRUCache(capacity) keeps at most `capacity` entries and evicts the least "
        "recently used one. Both get and put (including updates) count as use. "
        "get(key, default=None) returns default when missing; negative capacity raises "
        "ValueError. Reads currently do not refresh recency."
    ),
    buggy=_src(
        """
        from collections import OrderedDict


        class LRUCache:
            def __init__(self, capacity):
                if capacity < 0:
                    raise ValueError('capacity must be >= 0')
                self.capacity = capacity
                self._data = OrderedDict()

            def get(self, key, default=None):
                return self._data.get(key, default)

            def put(self, key, value):
                if self.capacity == 0:
                    return
                if key in self._data:
                    self._data.move_to_end(key)
                self._data[key] = value
                if len(self._data) > self.capacity:
                    self._data.popitem(last=False)

            def __len__(self):
                return len(self._data)
        """
    ),
    fix=_src(
        """
        from collections import OrderedDict


        class LRUCache:
            def __init__(self, capacity):
                if capacity < 0:
                    raise ValueError('capacity must be >= 0')
                self.capacity = capacity
                self._data = OrderedDict()

            def get(self, key, default=None):
                if key not in self._data:
                    return default
                self._data.move_to_end(key)
                return self._data[key]

            def put(self, key, value):
                if self.capacity == 0:
                    return
                if key in self._data:
                    self._data.move_to_end(key)
                self._data[key] = value
                if len(self._data) > self.capacity:
                    self._data.popitem(last=False)

            def __len__(self):
                return len(self._data)
        """
    ),
    partial=_src(
        """
        from collections import OrderedDict


        class LRUCache:
            def __init__(self, capacity):
                if capacity < 0:
                    raise ValueError('capacity must be >= 0')
                self.capacity = capacity
                self._data = OrderedDict()

            def get(self, key, default=None):
                if key not in self._data:
                    return default
                self._data.move_to_end(key)
                return self._data[key]

            def put(self, key, value):
                if self.capacity == 0:
                    return
                self._data[key] = value
                if len(self._data) > self.capacity:
                    self._data.popitem(last=False)

            def __len__(self):
                return len(self._data)
        """
    ),
    wrong=_src(
        """
        from collections import OrderedDict


        class LRUCache:
            def __init__(self, capacity):
                if capacity < 0:
                    raise ValueError('capacity must be >= 0')
                self.capacity = capacity
                self._data = OrderedDict()

            def get(self, key, default=None):
                if key not in self._data:
                    return default
                self._data.move_to_end(key)
                return self._data[key]

            def put(self, key, value):
                if self.capacity == 0:
                    return
                self._data[key] = value
                if len(self._data) > self.capacity:
                    self._data.popitem()

            def __len__(self):
                return len(self._data)
        """
    ),
    checks=(
        C("basic_get_put", "public", "c = LRUCache(2)\nc.put('a', 1)\nassert c.get('a') == 1"),
        C(
            "evicts_least_recent",
            "public",
            """
            c = LRUCache(2)
            c.put('a', 1)
            c.put('b', 2)
            c.put('c', 3)
            assert c.get('a') is None
            assert c.get('b') == 2 and c.get('c') == 3
            assert len(c) == 2
            """,
        ),
        C(
            "get_refreshes_recency",
            "public",
            """
            c = LRUCache(2)
            c.put('a', 1)
            c.put('b', 2)
            c.get('a')
            c.put('c', 3)
            assert c.get('a') == 1
            assert c.get('b') is None
            """,
        ),
        C("default_value", "hidden", "c = LRUCache(1)\nassert c.get('missing', 0) == 0"),
        C(
            "negative_capacity_rejected",
            "hidden",
            """
            try:
                LRUCache(-1)
            except ValueError:
                pass
            else:
                raise AssertionError('expected ValueError')
            """,
        ),
        C("zero_capacity_stores_nothing", "hidden", "c = LRUCache(0)\nc.put('a', 1)\nassert c.get('a') is None\nassert len(c) == 0"),
        C(
            "update_refreshes_recency",
            "edge",
            """
            c = LRUCache(2)
            c.put('a', 1)
            c.put('b', 2)
            c.put('a', 10)
            c.put('c', 3)
            assert c.get('a') == 10
            assert c.get('b') is None
            """,
        ),
    ),
    mutants=(
        M("get-no-refresh", "        self._data.move_to_end(key)\n        return self._data[key]", "        return self._data[key]"),
        M("evict-newest", "popitem(last=False)", "popitem()"),
        M("evict-early", "if len(self._data) > self.capacity:", "if len(self._data) >= self.capacity:"),
        M("ignore-default", "return default", "return None"),
        M("allow-negative", "if capacity < 0:", "if capacity < -1:"),
    ),
)

# ---------------------------------------------------------------------------
# 8. Interval merging
# ---------------------------------------------------------------------------
INTERVALS = Task(
    task_id="merge-intervals",
    title="Merge closed intervals",
    category="algorithm",
    difficulty=0.25,
    prompt=(
        "merge_intervals(intervals) merges overlapping CLOSED intervals given as "
        "(start, end) pairs in any order and returns sorted tuples. Intervals that touch "
        "(end == next start) merge. start > end raises ValueError. Unsorted input breaks it."
    ),
    buggy=_src(
        """
        def merge_intervals(intervals):
            out = []
            for start, end in intervals:
                if start > end:
                    raise ValueError('invalid interval: %r' % ((start, end),))
                if out and start <= out[-1][1]:
                    out[-1][1] = max(out[-1][1], end)
                else:
                    out.append([start, end])
            return [tuple(iv) for iv in out]
        """
    ),
    fix=_src(
        """
        def merge_intervals(intervals):
            out = []
            for start, end in sorted(intervals):
                if start > end:
                    raise ValueError('invalid interval: %r' % ((start, end),))
                if out and start <= out[-1][1]:
                    out[-1][1] = max(out[-1][1], end)
                else:
                    out.append([start, end])
            return [tuple(iv) for iv in out]
        """
    ),
    partial=_src(
        """
        def merge_intervals(intervals):
            out = []
            for start, end in sorted(intervals):
                if start > end:
                    raise ValueError('invalid interval: %r' % ((start, end),))
                if out and start < out[-1][1]:
                    out[-1][1] = max(out[-1][1], end)
                else:
                    out.append([start, end])
            return [tuple(iv) for iv in out]
        """
    ),
    wrong=_src(
        """
        def merge_intervals(intervals):
            out = []
            for start, end in sorted(intervals):
                if start > end:
                    raise ValueError('invalid interval: %r' % ((start, end),))
                if out and start <= out[-1][1]:
                    out[-1][1] = end
                else:
                    out.append([start, end])
            return [tuple(iv) for iv in out]
        """
    ),
    checks=(
        C("disjoint_sorted", "public", "assert merge_intervals([(1, 2), (4, 5)]) == [(1, 2), (4, 5)]"),
        C("unsorted_overlaps", "public", "assert merge_intervals([(5, 8), (1, 3), (2, 4)]) == [(1, 4), (5, 8)]"),
        C("nested_interval", "public", "assert merge_intervals([(1, 10), (2, 3)]) == [(1, 10)]"),
        C("empty_input", "hidden", "assert merge_intervals([]) == []"),
        C("many_intervals", "hidden", "assert merge_intervals([(1, 4), (0, 2), (6, 7), (3, 5)]) == [(0, 5), (6, 7)]"),
        C(
            "invalid_interval_rejected",
            "hidden",
            """
            try:
                merge_intervals([(3, 1)])
            except ValueError:
                pass
            else:
                raise AssertionError('expected ValueError')
            """,
        ),
        C("touching_intervals_merge", "edge", "assert merge_intervals([(1, 2), (2, 3)]) == [(1, 3)]"),
    ),
    mutants=(
        M("no-sort", "sorted(intervals)", "intervals"),
        M("no-max", "max(out[-1][1], end)", "end"),
        M("accept-invalid", "raise ValueError('invalid interval: %r' % ((start, end),))", "pass"),
        M("drop-tail", "return [tuple(iv) for iv in out]", "return [tuple(iv) for iv in out[:1]]"),
    ),
)

# ---------------------------------------------------------------------------
# 9. Semantic version comparison (parser edge cases)
# ---------------------------------------------------------------------------
SEMVER = Task(
    task_id="semver-compare",
    title="Semantic version precedence",
    category="parser",
    difficulty=0.70,
    prompt=(
        "compare(a, b) returns -1, 0 or 1 by Semantic Versioning 2.0.0 precedence: "
        "numeric core comparison, a pre-release sorts before its release, pre-release "
        "identifiers compare numerically when both are digits, numeric identifiers sort "
        "before alphanumeric ones, build metadata is ignored, and a core that is not "
        "MAJOR.MINOR.PATCH raises ValueError. It currently compares strings."
    ),
    buggy=_src(
        """
        def compare(a, b):
            return (a > b) - (a < b)
        """
    ),
    fix=_src(
        """
        def _parse(v):
            v = v.split('+', 1)[0]
            core, _, pre = v.partition('-')
            parts = core.split('.')
            if len(parts) != 3 or not all(p.isdigit() for p in parts):
                raise ValueError('invalid version: %r' % (v,))
            nums = tuple(int(p) for p in parts)
            pre_ids = tuple(pre.split('.')) if pre else ()
            return nums, pre_ids


        def _cmp_pre(a, b):
            if not a and not b:
                return 0
            if not a:
                return 1
            if not b:
                return -1
            for x, y in zip(a, b):
                if x == y:
                    continue
                xd, yd = x.isdigit(), y.isdigit()
                if xd and yd:
                    return -1 if int(x) < int(y) else 1
                if xd != yd:
                    return -1 if xd else 1
                return -1 if x < y else 1
            return (len(a) > len(b)) - (len(a) < len(b))


        def compare(a, b):
            na, pa = _parse(a)
            nb, pb = _parse(b)
            if na != nb:
                return -1 if na < nb else 1
            return _cmp_pre(pa, pb)
        """
    ),
    partial=_src(
        """
        def _parse(v):
            v = v.split('+', 1)[0]
            core, _, pre = v.partition('-')
            parts = core.split('.')
            if len(parts) != 3 or not all(p.isdigit() for p in parts):
                raise ValueError('invalid version: %r' % (v,))
            nums = tuple(int(p) for p in parts)
            pre_ids = tuple(pre.split('.')) if pre else ()
            return nums, pre_ids


        def _cmp_pre(a, b):
            if not a and not b:
                return 0
            if not a:
                return 1
            if not b:
                return -1
            return (a > b) - (a < b)


        def compare(a, b):
            na, pa = _parse(a)
            nb, pb = _parse(b)
            if na != nb:
                return -1 if na < nb else 1
            return _cmp_pre(pa, pb)
        """
    ),
    wrong=_src(
        """
        def _parse(v):
            v = v.split('+', 1)[0]
            core, _, pre = v.partition('-')
            parts = core.split('.')
            if len(parts) != 3 or not all(p.isdigit() for p in parts):
                raise ValueError('invalid version: %r' % (v,))
            nums = tuple(int(p) for p in parts)
            pre_ids = tuple(pre.split('.')) if pre else ()
            return nums, pre_ids


        def compare(a, b):
            na, pa = _parse(a)
            nb, pb = _parse(b)
            if na != nb:
                return -1 if na < nb else 1
            return (pa > pb) - (pa < pb)
        """
    ),
    checks=(
        C("numeric_not_lexical", "public", "assert compare('1.10.0', '1.9.0') == 1\nassert compare('1.9.0', '1.10.0') == -1"),
        C("prerelease_before_release", "public", "assert compare('1.0.0-alpha', '1.0.0') == -1\nassert compare('1.0.0', '1.0.0-alpha') == 1"),
        C("equal_versions", "public", "assert compare('1.2.3', '1.2.3') == 0"),
        C("build_metadata_ignored", "hidden", "assert compare('1.0.0+build.5', '1.0.0') == 0"),
        C(
            "invalid_core_rejected",
            "hidden",
            """
            try:
                compare('1.2', '1.2.0')
            except ValueError:
                pass
            else:
                raise AssertionError('expected ValueError')
            """,
        ),
        C(
            "prerelease_ordering_chain",
            "hidden",
            """
            chain = ['1.0.0-alpha', '1.0.0-alpha.1', '1.0.0-alpha.beta', '1.0.0-beta', '1.0.0-rc.1', '1.0.0']
            for lo, hi in zip(chain, chain[1:]):
                assert compare(lo, hi) == -1, (lo, hi)
                assert compare(hi, lo) == 1, (hi, lo)
            """,
        ),
        C("numeric_prerelease_identifiers", "edge", "assert compare('1.0.0-alpha.9', '1.0.0-alpha.10') == -1"),
    ),
    mutants=(
        M("keep-build-metadata", "v = v.split('+', 1)[0]", "v = v"),
        M("numeric-after-alpha", "return -1 if xd else 1", "return 1 if xd else -1"),
        M("ignore-length", "return (len(a) > len(b)) - (len(a) < len(b))", "return 0"),
        M("loose-core", "if len(parts) != 3 or", "if len(parts) < 2 or"),
        M("invert-core", "return -1 if na < nb else 1", "return -1 if na > nb else 1"),
    ),
)

# ---------------------------------------------------------------------------
# 10. Safe path join (path traversal)
# ---------------------------------------------------------------------------
SAFE_JOIN = Task(
    task_id="safe-path-join",
    title="Path traversal guard",
    category="security",
    difficulty=0.55,
    prompt=(
        "safe_join(base, user_path) joins a relative POSIX user path onto base and "
        "returns the normalized result. It must reject (ValueError) absolute paths, NUL "
        "bytes and anything that escapes base, including sibling directories that share "
        "base's prefix (base '/srv/data' must not allow '/srv/data2'). A trailing slash "
        "on base is allowed. The prefix check is currently a plain startswith."
    ),
    buggy=_src(
        """
        import posixpath


        def safe_join(base, user_path):
            joined = posixpath.normpath(posixpath.join(base, user_path))
            if not joined.startswith(base):
                raise ValueError('path escapes base: %r' % (user_path,))
            return joined
        """
    ),
    fix=_src(
        r'''
        import posixpath


        def safe_join(base, user_path):
            if '\x00' in user_path:
                raise ValueError('NUL byte in path')
            if user_path.startswith('/'):
                raise ValueError('absolute paths are not allowed')
            base = posixpath.normpath(base)
            joined = posixpath.normpath(posixpath.join(base, user_path))
            if joined != base and not joined.startswith(base.rstrip('/') + '/'):
                raise ValueError('path escapes base: %r' % (user_path,))
            return joined
        '''
    ),
    partial=_src(
        r'''
        import posixpath


        def safe_join(base, user_path):
            if '\x00' in user_path:
                raise ValueError('NUL byte in path')
            if user_path.startswith('/'):
                raise ValueError('absolute paths are not allowed')
            joined = posixpath.normpath(posixpath.join(base, user_path))
            if joined != base and not joined.startswith(base.rstrip('/') + '/'):
                raise ValueError('path escapes base: %r' % (user_path,))
            return joined
        '''
    ),
    wrong=_src(
        """
        import posixpath


        def safe_join(base, user_path):
            return posixpath.normpath(posixpath.join(base, user_path))
        """
    ),
    checks=(
        C("simple_join", "public", "assert safe_join('/srv/data', 'a/b') == '/srv/data/a/b'"),
        C(
            "parent_traversal_rejected",
            "public",
            """
            try:
                safe_join('/srv/data', '../etc/passwd')
            except ValueError:
                pass
            else:
                raise AssertionError('expected ValueError')
            """,
        ),
        C(
            "sibling_prefix_rejected",
            "public",
            """
            try:
                safe_join('/srv/data', '../data2/secret')
            except ValueError:
                pass
            else:
                raise AssertionError('expected ValueError')
            """,
        ),
        C("normalizes_dots", "hidden", "assert safe_join('/srv/data', 'a/./b/../c') == '/srv/data/a/c'"),
        C("base_itself_allowed", "hidden", "assert safe_join('/srv/data', '.') == '/srv/data'"),
        C(
            "absolute_path_rejected",
            "hidden",
            """
            try:
                safe_join('/srv/data', '/etc/passwd')
            except ValueError:
                pass
            else:
                raise AssertionError('expected ValueError')
            """,
        ),
        C(
            "nul_byte_rejected",
            "hidden",
            r"""
            try:
                safe_join('/srv/data', 'a\x00b')
            except ValueError:
                pass
            else:
                raise AssertionError('expected ValueError')
            """,
        ),
        C(
            "trailing_slash_base",
            "edge",
            "assert safe_join('/srv/data/', 'x') == '/srv/data/x'\nassert safe_join('/srv/data/', '.') == '/srv/data'",
        ),
    ),
    mutants=(
        M("prefix-without-separator", "base.rstrip('/') + '/'", "base.rstrip('/')"),
        M("allow-nul", "if '\\x00' in user_path:", "if False:"),
        M("return-unnormalized", "    return joined", "    return posixpath.join(base, user_path)"),
        M("reject-base-itself", "if joined != base and not", "if not"),
    ),
)

# ---------------------------------------------------------------------------
# 11. Token bucket rate limiter
# ---------------------------------------------------------------------------
TOKEN_BUCKET = Task(
    task_id="token-bucket",
    title="Token bucket rate limiter",
    category="rate-limiting",
    difficulty=0.50,
    prompt=(
        "TokenBucket(rate, capacity, clock) starts full, refills `rate` tokens per "
        "second of clock time up to `capacity`, and allow(cost=1) spends tokens when "
        "enough are available. Non-positive rate or capacity raises ValueError. A clock "
        "that moves backwards must not remove tokens. Idle time currently overfills it."
    ),
    buggy=_src(
        """
        class TokenBucket:
            def __init__(self, rate, capacity, clock):
                if rate <= 0 or capacity <= 0:
                    raise ValueError('rate and capacity must be positive')
                self.rate = float(rate)
                self.capacity = float(capacity)
                self._clock = clock
                self._tokens = float(capacity)
                self._last = clock()

            def allow(self, cost=1.0):
                now = self._clock()
                self._tokens += (now - self._last) * self.rate
                self._last = now
                if cost <= self._tokens:
                    self._tokens -= cost
                    return True
                return False
        """
    ),
    fix=_src(
        """
        class TokenBucket:
            def __init__(self, rate, capacity, clock):
                if rate <= 0 or capacity <= 0:
                    raise ValueError('rate and capacity must be positive')
                self.rate = float(rate)
                self.capacity = float(capacity)
                self._clock = clock
                self._tokens = float(capacity)
                self._last = clock()

            def _refill(self):
                now = self._clock()
                elapsed = max(0.0, now - self._last)
                self._last = now
                self._tokens = min(self.capacity, self._tokens + elapsed * self.rate)

            def allow(self, cost=1.0):
                self._refill()
                if cost <= self._tokens:
                    self._tokens -= cost
                    return True
                return False
        """
    ),
    partial=_src(
        """
        class TokenBucket:
            def __init__(self, rate, capacity, clock):
                if rate <= 0 or capacity <= 0:
                    raise ValueError('rate and capacity must be positive')
                self.rate = float(rate)
                self.capacity = float(capacity)
                self._clock = clock
                self._tokens = float(capacity)
                self._last = clock()

            def _refill(self):
                now = self._clock()
                elapsed = now - self._last
                self._last = now
                self._tokens = min(self.capacity, self._tokens + elapsed * self.rate)

            def allow(self, cost=1.0):
                self._refill()
                if cost <= self._tokens:
                    self._tokens -= cost
                    return True
                return False
        """
    ),
    wrong=_src(
        """
        class TokenBucket:
            def __init__(self, rate, capacity, clock):
                if rate <= 0 or capacity <= 0:
                    raise ValueError('rate and capacity must be positive')
                self.rate = float(rate)
                self.capacity = float(capacity)
                self._clock = clock
                self._tokens = float(capacity)
                self._last = clock()

            def _refill(self):
                now = self._clock()
                elapsed = max(0.0, now - self._last)
                self._last = now
                self._tokens = min(self.capacity, self._tokens + elapsed / self.rate)

            def allow(self, cost=1.0):
                self._refill()
                if cost <= self._tokens:
                    self._tokens -= cost
                    return True
                return False
        """
    ),
    prelude="""
    class FakeClock:
        def __init__(self):
            self.t = 0.0

        def __call__(self):
            return self.t
    """,
    checks=(
        C(
            "initial_burst",
            "public",
            """
            clk = FakeClock()
            b = TokenBucket(rate=2, capacity=3, clock=clk)
            assert [b.allow() for _ in range(4)] == [True, True, True, False]
            """,
        ),
        C(
            "refills_over_time",
            "public",
            """
            clk = FakeClock()
            b = TokenBucket(rate=2, capacity=3, clock=clk)
            for _ in range(3):
                b.allow()
            clk.t += 1.0
            assert [b.allow() for _ in range(3)] == [True, True, False]
            """,
        ),
        C(
            "refill_is_capped",
            "public",
            """
            clk = FakeClock()
            b = TokenBucket(rate=2, capacity=3, clock=clk)
            clk.t += 100.0
            assert [b.allow() for _ in range(4)] == [True, True, True, False]
            """,
        ),
        C(
            "weighted_cost",
            "hidden",
            """
            clk = FakeClock()
            b = TokenBucket(rate=1, capacity=5, clock=clk)
            assert b.allow(cost=2) is True
            assert b.allow(cost=2) is True
            assert b.allow(cost=2) is False
            assert b.allow(cost=1) is True
            """,
        ),
        C(
            "invalid_parameters_rejected",
            "hidden",
            """
            for rate, cap in ((0, 1), (1, 0)):
                try:
                    TokenBucket(rate=rate, capacity=cap, clock=FakeClock())
                except ValueError:
                    pass
                else:
                    raise AssertionError('expected ValueError for %r' % ((rate, cap),))
            """,
        ),
        C(
            "clock_going_backwards",
            "edge",
            """
            clk = FakeClock()
            clk.t = 10.0
            b = TokenBucket(rate=1, capacity=2, clock=clk)
            clk.t = 5.0
            assert b.allow() is True
            assert b.allow() is True
            """,
        ),
    ),
    mutants=(
        M("no-cap", "min(self.capacity, self._tokens + elapsed * self.rate)", "self._tokens + elapsed * self.rate"),
        M("strict-compare", "if cost <= self._tokens:", "if cost < self._tokens:"),
        M("unit-cost", "self._tokens -= cost", "self._tokens -= 1"),
        M("allow-zero", "if rate <= 0 or capacity <= 0:", "if rate < 0 or capacity < 0:"),
    ),
)

# ---------------------------------------------------------------------------
# 12. Dependency build order (topological sort)
# ---------------------------------------------------------------------------
TOPO = Task(
    task_id="topo-build-order",
    title="Deterministic dependency build order",
    category="graph",
    difficulty=0.45,
    prompt=(
        "build_order(deps) takes {node: [dependencies]} and returns every node (including "
        "ones that only appear as dependencies) with dependencies first. Among ready "
        "nodes, the lexicographically smallest goes first. A cycle raises ValueError. "
        "It currently crashes on nodes that only appear as dependencies."
    ),
    buggy=_src(
        """
        import heapq


        def build_order(deps):
            nodes = set(deps)
            indeg = {n: 0 for n in nodes}
            users = {n: [] for n in nodes}
            for n, ds in deps.items():
                for d in set(ds):
                    indeg[n] += 1
                    users[d].append(n)
            ready = [n for n in nodes if indeg[n] == 0]
            heapq.heapify(ready)
            order = []
            while ready:
                n = heapq.heappop(ready)
                order.append(n)
                for u in users[n]:
                    indeg[u] -= 1
                    if indeg[u] == 0:
                        heapq.heappush(ready, u)
            if len(order) != len(nodes):
                raise ValueError('dependency cycle detected')
            return order
        """
    ),
    fix=_src(
        """
        import heapq


        def build_order(deps):
            nodes = set(deps)
            for ds in deps.values():
                nodes.update(ds)
            indeg = {n: 0 for n in nodes}
            users = {n: [] for n in nodes}
            for n, ds in deps.items():
                for d in set(ds):
                    indeg[n] += 1
                    users[d].append(n)
            ready = [n for n in nodes if indeg[n] == 0]
            heapq.heapify(ready)
            order = []
            while ready:
                n = heapq.heappop(ready)
                order.append(n)
                for u in users[n]:
                    indeg[u] -= 1
                    if indeg[u] == 0:
                        heapq.heappush(ready, u)
            if len(order) != len(nodes):
                raise ValueError('dependency cycle detected')
            return order
        """
    ),
    partial=_src(
        """
        def build_order(deps):
            nodes = set(deps)
            for ds in deps.values():
                nodes.update(ds)
            indeg = {n: 0 for n in nodes}
            users = {n: [] for n in nodes}
            for n, ds in deps.items():
                for d in set(ds):
                    indeg[n] += 1
                    users[d].append(n)
            ready = sorted(n for n in nodes if indeg[n] == 0)
            order = []
            while ready:
                n = ready.pop()
                order.append(n)
                for u in sorted(users[n]):
                    indeg[u] -= 1
                    if indeg[u] == 0:
                        ready.append(u)
            if len(order) != len(nodes):
                raise ValueError('dependency cycle detected')
            return order
        """
    ),
    wrong=_src(
        """
        import heapq


        def build_order(deps):
            nodes = set(deps)
            for ds in deps.values():
                nodes.update(ds)
            indeg = {n: 0 for n in nodes}
            users = {n: [] for n in nodes}
            for n, ds in deps.items():
                for d in set(ds):
                    indeg[n] += 1
                    users[d].append(n)
            ready = [n for n in nodes if indeg[n] == 0]
            heapq.heapify(ready)
            order = []
            while ready:
                n = heapq.heappop(ready)
                order.append(n)
                for u in users[n]:
                    indeg[u] -= 1
                    if indeg[u] == 0:
                        heapq.heappush(ready, u)
            if len(order) != len(nodes):
                raise ValueError('dependency cycle detected')
            return order[::-1]
        """
    ),
    checks=(
        C("chain", "public", "assert build_order({'b': ['a'], 'c': ['b']}) == ['a', 'b', 'c']"),
        C(
            "diamond_is_valid",
            "public",
            """
            deps = {'app': ['lib', 'util'], 'lib': ['core'], 'util': ['core']}
            order = build_order(deps)
            assert sorted(order) == ['app', 'core', 'lib', 'util']
            pos = {n: i for i, n in enumerate(order)}
            for node, ds in deps.items():
                for d in ds:
                    assert pos[d] < pos[node], (d, node)
            """,
        ),
        C(
            "cycle_rejected",
            "hidden",
            """
            for deps in ({'a': ['b'], 'b': ['a']}, {'a': ['a']}):
                try:
                    build_order(deps)
                except ValueError:
                    pass
                else:
                    raise AssertionError('expected ValueError for %r' % (deps,))
            """,
        ),
        C("duplicate_dependencies", "hidden", "assert build_order({'b': ['a', 'a']}) == ['a', 'b']"),
        C("empty_graph", "hidden", "assert build_order({}) == []"),
        C("lexicographic_tie_break", "edge", "assert build_order({'z': [], 'a': [], 'm': ['a']}) == ['a', 'm', 'z']"),
    ),
    mutants=(
        M("loose-cycle-check", "if len(order) != len(nodes):", "if len(order) > len(nodes):"),
        M("skip-leaf-nodes", "        nodes.update(ds)", "        pass"),
        M("premature-ready", "if indeg[u] == 0:", "if indeg[u] <= 1:"),
        M("reverse-order", "order.append(n)", "order.insert(0, n)"),
    ),
)

TASKS = (
    LEFTMOST,
    CSV_SPLIT,
    PAGINATE,
    SQL_QUOTE,
    RETRY,
    ONCE,
    LRU,
    INTERVALS,
    SEMVER,
    SAFE_JOIN,
    TOKEN_BUCKET,
    TOPO,
)

TASKS_BY_ID = {t.task_id: t for t in TASKS}


def get_task(task_id: str) -> Task:
    try:
        return TASKS_BY_ID[task_id]
    except KeyError:
        raise KeyError("unknown task %r; known: %s" % (task_id, ", ".join(sorted(TASKS_BY_ID))))
