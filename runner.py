import json
import ast
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path
import sys

# The tested code gets only these environment variables, so it never inherits API keys
CHILD_ENV_VARS = ("LANG", "LC_ALL", "LC_CTYPE", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR")
POLL_INTERVAL = 0.05  # seconds between checks for progress
MAX_STDERR = 64 * 1024  # only the end of stderr is needed, for the crash reason

HARNESS = r"""
import json
import math
import sys
from pathlib import Path

failed = False

def record(message, score):
    global failed
    # One JSON array per line; json.dumps escapes newlines and other line separators
    with open("result.txt", "a", encoding="utf-8") as file:
        file.write(json.dumps([message, score]) + "\n")
    if score != 1:
        failed = True

def json_key(key):
    # JSON only has string keys, so {1: "a"} is written as {"1": "a"} in the tests
    if key is None or isinstance(key, (bool, int, float)):
        return json.dumps(key)
    return key

def matches(result, expected):
    if isinstance(expected, list) and isinstance(result, (list, tuple)):
        # JSON has no tuples, so a tuple matches a list with the same items
        return len(result) == len(expected) and all(map(matches, result, expected))
    if isinstance(expected, dict) and isinstance(result, dict):
        items = {json_key(key): value for key, value in result.items()}
        return (len(items) == len(result) and items.keys() == expected.keys()
                and all(matches(items[key], expected[key]) for key in expected))
    # bool is a subclass of int, so handle it first: True must not match 1
    if isinstance(result, bool) or isinstance(expected, bool):
        return type(result) is type(expected) and result == expected
    # Two ints: compare exactly (isclose would overflow or round big ints)
    if isinstance(result, int) and isinstance(expected, int):
        return result == expected
    # At least one float: allow floating-point tolerance
    if isinstance(result, (int, float)) and isinstance(expected, (int, float)):
        try:
            return math.isclose(result, expected)
        except OverflowError:
            # int too large to convert to float; exact comparison still works
            return result == expected
    return result == expected

namespace = {"__name__": "solution"}
source = Path("solution.py").read_text(encoding="utf-8")
try:
    exec(compile(source, "solution.py", "exec"), namespace)
except BaseException as e:
    Path("import_error.txt").write_text(f"{type(e).__name__}: {e}", encoding="utf-8")
    sys.exit(1)
Path("imported.txt").touch()  # tells the runner a later hang is in a test, not on import

tests = json.loads(Path("tests_json.json").read_text(encoding="utf-8"))
fail_fast = sys.argv[1] == "1"  # stop at the first failing test

for test in tests:
    if fail_fast and failed:
        break
    if not isinstance(test, dict) or "func" not in test or ("expected" not in test and "raises" not in test):
        record(f"Error: malformed test case. Test ran: {test}", 0)
        continue

    func = namespace.get(test["func"])
    args, kwargs = test.get("args", []), test.get("kwargs", {})

    if not callable(func):
        record(f"Error: function '{test['func']}' not found. Test ran: {test}", 0)
        continue
    test_text = str(test)  # taken before the call, which may modify the arguments
    try:
        result = func(*args, **kwargs)
        if "raises" in test:
            record(f"Failed: Expected {test['raises']}, but got nothing. Test ran: {test_text}", 0)
        elif matches(result, test.get("expected")):
            record("Pass", 1)
        else:
            record(f"Failed: Expected {test.get('expected')}, but got {result}. Test ran: {test_text}", 0)
    except BaseException as e:  # BaseException also catches exit()/sys.exit() inside the function
        if "raises" in test and type(e).__name__ == test["raises"]:
            record("Pass", 1)
        elif "raises" in test:
            record(f"Failed: Expected {test['raises']}, but got {type(e).__name__}. Test ran: {test_text}", 0)
        else:
            record(f"Error: {type(e).__name__}. Test ran: {test_text}", 0)
"""

class InvalidTestsError(ValueError):
    """The model's reply can't be used as a list of tests."""

def _strip_code_fence(text: str) -> str:
    # LLMs often wrap JSON in ```json ... ``` despite being told not to
    match = re.search(r"```[\w-]*\s*\n(.*?)```", text, re.DOTALL)
    return (match.group(1) if match else text).strip()

def parse_tests(text: str) -> list:
    """Parse the model's reply into a JSON-safe list of test dicts.

    Call this once, where the reply comes in: everything after takes the list.
    Raises InvalidTestsError on anything unusable."""
    try:
        text = _strip_code_fence(text)
        try:
            tests = json.loads(text)
        except json.JSONDecodeError:
            # Fallback for Python-style replies (True/None, single quotes, tuples)
            tests = ast.literal_eval(text)

        if isinstance(tests, dict):
            tests = [tests]  # a single test case instead of an array
        if not isinstance(tests, (list, tuple)):
            raise ValueError(f"expected a list of tests, got {type(tests).__name__}")

        # Round-trip through JSON: turns tuples into lists, and fails here (not
        # later in run_harness) on values JSON can't hold, such as sets
        return json.loads(json.dumps(list(tests)))
    except Exception as e:
        raise InvalidTestsError(f"Could not parse the tests: {type(e).__name__}: {e}") from e

def _read_results(result_file: Path):
    """Return the results up to the first bad or half-written line.

    The tested code can write to this file, so nothing in it is trusted to be valid."""
    if not result_file.is_file():
        return []
    results = []
    for line in result_file.read_bytes().split(b"\n")[:-1]:  # the last piece has no newline yet
        try:
            message, score = json.loads(line)
        except (ValueError, TypeError):
            break
        if not isinstance(message, str) or score not in (0, 1):
            break
        results.append((message, score))
    return results

def _read_tail(path: Path) -> str:
    if not path.is_file():
        return ""
    with open(path, "rb") as file:
        file.seek(max(0, path.stat().st_size - MAX_STDERR))
        return file.read().decode("utf-8", errors="replace")

def _last_line(text: str) -> str:
    lines = [line for line in (text or "").splitlines() if line.strip()]
    return lines[-1] if lines else "no error output"

def _progress(run_dir: Path):
    """A value that changes when the import finishes and whenever a test finishes."""
    result_file = run_dir/"result.txt"
    size = result_file.stat().st_size if result_file.is_file() else 0
    return (run_dir/"imported.txt").exists(), size

def _wait(process, run_dir: Path, timeout: float, test_count: int) -> bool:
    """Wait for the harness, restarting the clock at each step. Return True if it timed out."""
    step_started = run_started = time.monotonic()
    run_limit = timeout * (test_count + 1)  # import + tests: faked progress can't stall us forever
    last_progress = (False, 0)
    while True:
        try:
            process.wait(POLL_INTERVAL)
            return False
        except subprocess.TimeoutExpired:
            pass

        now = time.monotonic()
        progress = _progress(run_dir)
        if progress != last_progress:
            last_progress, step_started = progress, now
        if now - step_started >= timeout or now - run_started >= run_limit:
            return True

def _run_once(code: str, test_list: list, timeout: float, fail_fast: bool):
    """Run the harness in one process until it finishes, hangs or dies.

    Return (results, imported, reason), where reason says why it stopped."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        (tmp/"solution.py").write_text(code, encoding="utf-8")
        (tmp/"harness.py").write_text(HARNESS, encoding="utf-8")
        (tmp/"tests_json.json").write_text(json.dumps(test_list), encoding="utf-8")

        stderr_file = tmp/"stderr.txt"
        with open(stderr_file, "wb") as stderr:
            process = subprocess.Popen(
                [sys.executable, "-I", "-X", "utf8", "harness.py", "1" if fail_fast else "0"],
                cwd=tmp,
                env={name: os.environ[name] for name in CHILD_ENV_VARS if name in os.environ},
                stdin=subprocess.DEVNULL,   # input() fails fast instead of hanging
                stdout=subprocess.DEVNULL,  # keep the code's prints off our report
                stderr=stderr,
            )
            try:
                timed_out = _wait(process, tmp, timeout, len(test_list))
            finally:
                process.kill()
                process.wait()

        results = _read_results(tmp/"result.txt")[:len(test_list)]
        import_error = _read_tail(tmp/"import_error.txt")
        imported = bool(results) or (not import_error and (tmp/"imported.txt").exists())
        if import_error:
            reason = import_error
        elif timed_out:
            reason = f"timeout after {timeout}s"
        else:
            reason = _last_line(_read_tail(stderr_file))
            if imported:
                reason = f"Harness crashed ({reason})"
        return results, imported, reason

def run_harness(code: str, tests: list, timeout: float, fail_fast: bool = False):
    """Run every test and return one (message, score) per test.

    `timeout` applies to the import and to each test separately: if a test hangs
    or crashes the process, it is recorded as failed and the harness is restarted
    from the next test.

    With `fail_fast`, the run stops at the first failing test, so the results
    may cover fewer tests than were given."""
    # Kept in this process, so the tested code can't erase results or undo progress
    results = []
    while len(results) < len(tests):
        remaining = tests[len(results):]
        new_results, imported, reason = _run_once(code, remaining, timeout, fail_fast)
        results.extend(new_results)

        if len(results) == len(tests):
            break
        if fail_fast and any(score != 1 for _, score in new_results):
            break
        if not imported:
            # The module itself failed or hung: no test can run
            results.extend((f"Error: code failed on import ({reason}). Test ran: {test}", 0)
                           for test in remaining)
            break

        # The next test hung or killed the process: fail it, resume after it
        reason = reason[0].upper() + reason[1:]
        results.append((f"Error: {reason}. Test ran: {tests[len(results)]}", 0))
        if fail_fast:
            break
    return results
