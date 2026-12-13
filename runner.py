import json
import ast
import re
import subprocess
import tempfile
from pathlib import Path
import sys

HARNESS = r"""
import json
import math
import sys
from pathlib import Path

def record(message, score):
    # One JSON array per line; json.dumps escapes newlines and other line separators
    with open("result.txt", "a", encoding="utf-8") as file:
        file.write(json.dumps([message, score]) + "\n")

def matches(result, expected):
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
start = int(sys.argv[1])  # the runner restarts from here after a hang or crash

for test in tests[start:]:
    if not isinstance(test, dict) or "func" not in test:
        record(f"Error: malformed test case. Test ran: {test}", 0)
        continue

    func = namespace.get(test["func"])
    args, kwargs = test.get("args", []), test.get("kwargs", {})

    if not callable(func):
        record(f"Error: function '{test['func']}' not found. Test ran: {test}", 0)
        continue
    try:
        result = func(*args, **kwargs)
        if "raises" in test:
            record(f"Failed: Expected {test['raises']}, but got nothing. Test ran: {test}", 0)
        elif matches(result, test.get("expected")):
            record("Pass", 1)
        else:
            record(f"Failed: Expected {test.get('expected')}, but got {result}. Test ran: {test}", 0)
    except BaseException as e:  # BaseException also catches exit()/sys.exit() inside the function
        if "raises" in test and type(e).__name__ == test["raises"]:
            record("Pass", 1)
        elif "raises" in test:
            record(f"Failed: Expected {test['raises']}, but got {type(e).__name__}. Test ran: {test}", 0)
        else:
            record(f"Error: {type(e).__name__}. Test ran: {test}", 0)
"""

def _strip_code_fence(text: str) -> str:
    # LLMs often wrap JSON in ```json ... ``` despite being told not to
    match = re.search(r"```[\w-]*\s*\n(.*?)```", text, re.DOTALL)
    return (match.group(1) if match else text).strip()

def _load_json_test(text: str):
    """Parse the model's tests into a JSON-safe list of test dicts.

    Raises ValueError/TypeError/SyntaxError on anything unusable, which the
    grader reports as "Could not parse the tests"."""
    text = _strip_code_fence(text)
    try:
        tests = json.loads(text)
    except json.decoder.JSONDecodeError:
        # Fallback for Python-style replies (True/None, single quotes, tuples)
        tests = ast.literal_eval(text)

    if isinstance(tests, dict):
        tests = [tests]  # a single test case instead of an array
    if not isinstance(tests, (list, tuple)):
        raise ValueError(f"expected a list of tests, got {type(tests).__name__}")

    # Round-trip through JSON: turns tuples into lists, and fails here (not
    # later in run_harness) on values JSON can't hold, such as sets
    return json.loads(json.dumps(list(tests)))

def _append_result(result_file: Path, message: str, score: int):
    with open(result_file, "a", encoding="utf-8") as file:
        file.write(json.dumps([message, score]) + "\n")

def _read_results(result_file: Path):
    if not result_file.exists():
        return []
    lines = result_file.read_text(encoding="utf-8").split("\n")
    return [tuple(json.loads(line)) for line in lines if line]

def _last_line(text: str) -> str:
    lines = [line for line in (text or "").splitlines() if line.strip()]
    return lines[-1] if lines else "no error output"

def run_harness(code: str, tests, timeout: int):
    """Run every test and return one (message, score) per test.

    `timeout` applies per test: if a test hangs or crashes the process, it is
    recorded as failed and the harness is restarted from the next test."""
    test_list = _load_json_test(tests)

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp/"solution.py").write_text(code, encoding="utf-8")
        (tmp/"harness.py").write_text(HARNESS, encoding="utf-8")
        (tmp/"tests_json.json").write_text(json.dumps(test_list), encoding="utf-8")

        result_file = tmp/"result.txt"
        imported_marker = tmp/"imported.txt"
        import_error_file = tmp/"import_error.txt"

        start = 0
        while start < len(test_list):
            imported_marker.unlink(missing_ok=True)
            timed_out, stderr = False, ""
            try:
                process = subprocess.run(
                    [sys.executable, "-I", "harness.py", str(start)],
                    cwd=tmp, timeout=timeout,
                    capture_output=True, text=True,  # keep the code's prints off our report
                    stdin=subprocess.DEVNULL,        # input() fails fast instead of hanging
                )
                stderr = process.stderr
            except subprocess.TimeoutExpired:
                timed_out = True

            done = len(_read_results(result_file))
            if done >= len(test_list):
                break

            if import_error_file.exists() or not imported_marker.exists():
                # The module itself failed or hung: no test can run
                if import_error_file.exists():
                    reason = import_error_file.read_text(encoding="utf-8")
                elif timed_out:
                    reason = f"timeout after {timeout}s"
                else:
                    reason = _last_line(stderr)
                for test in test_list[done:]:
                    _append_result(result_file, f"Error: code failed on import ({reason}). Test ran: {test}", 0)
                break

            # Test number `done` hung or killed the process: fail it, resume after it
            reason = f"Timeout after {timeout}s" if timed_out else f"Harness crashed ({_last_line(stderr)})"
            _append_result(result_file, f"Error: {reason}. Test ran: {test_list[done]}", 0)
            start = done + 1

        return _read_results(result_file)
