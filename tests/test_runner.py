import json
import time

import pytest

from runner import (
    _last_line,
    _read_results,
    _strip_code_fence,
    InvalidTestsError,
    parse_tests,
    run_harness,
)


def run(code, tests, timeout=5):
    """Run the harness with tests given as Python objects."""
    return run_harness(code, tests, timeout)


# --- _strip_code_fence -------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ('[{"func": "f"}]', '[{"func": "f"}]'),
    ('```json\n[1, 2]\n```', "[1, 2]"),
    ('```\n[1, 2]\n```', "[1, 2]"),
    ('Here you go:\n```json-lines\n[1]\n```\nThanks', "[1]"),
    ("   [1]  \n", "[1]"),
])
def test_strip_code_fence(text, expected):
    assert _strip_code_fence(text) == expected


# --- parse_tests ---------------------------------------------------------

def test_load_json_list():
    tests = parse_tests('[{"func": "add", "args": [1, 2], "expected": 3}]')
    assert tests == [{"func": "add", "args": [1, 2], "expected": 3}]


def test_load_python_literal_fallback():
    text = "[{'func': 'f', 'args': (1, None), 'expected': True}]"
    # Tuples become lists after the JSON round-trip
    assert parse_tests(text) == [{"func": "f", "args": [1, None], "expected": True}]


def test_load_single_dict_is_wrapped():
    assert parse_tests('{"func": "f"}') == [{"func": "f"}]


def test_load_fenced_json():
    assert parse_tests('```json\n[{"func": "f"}]\n```') == [{"func": "f"}]


def test_load_empty_list():
    assert parse_tests("[]") == []


@pytest.mark.parametrize("text", [
    '"just a string"',
    "42",
    "[{'func': 'f', 'expected': {1, 2}}]",  # sets aren't JSON
    "not json at all",
    "[1, 2",
    "",
    None,
])
def test_load_rejects_unusable_input(text):
    with pytest.raises(InvalidTestsError, match="^Could not parse the tests: "):
        parse_tests(text)


# --- result file helpers -----------------------------------------------------

def test_read_results_missing_file(tmp_path):
    assert _read_results(tmp_path / "nope.txt") == []


def test_read_results_roundtrip(tmp_path):
    result_file = tmp_path / "result.txt"
    result_file.write_text(json.dumps(["Pass", 1]) + "\n" + json.dumps(["multi\nline message", 0]) + "\n")
    assert _read_results(result_file) == [("Pass", 1), ("multi\nline message", 0)]


@pytest.mark.parametrize("bad_line", [
    b"junk\n", b"\xff\xfe\n", b"5\n", b'["Pass"]\n', b'[1, 1]\n', b'["Pass", []]\n',
    b'["Pass", 1]',  # still being written when the process was killed
])
def test_read_results_stops_at_a_bad_line(tmp_path, bad_line):
    result_file = tmp_path / "result.txt"
    result_file.write_bytes(b'["Pass", 1]\n' + bad_line)
    assert _read_results(result_file) == [("Pass", 1)]


@pytest.mark.parametrize("text, expected", [
    ("Traceback\n  File x\nValueError: boom\n\n", "ValueError: boom"),
    ("", "no error output"),
    (None, "no error output"),
    ("   \n\t\n", "no error output"),
])
def test_last_line(text, expected):
    assert _last_line(text) == expected


# --- run_harness: outcomes per test ------------------------------------------

ADD = "def add(a, b):\n    return a + b\n"


def test_all_pass():
    results = run(ADD, [
        {"func": "add", "args": [1, 2], "expected": 3},
        {"func": "add", "kwargs": {"a": "x", "b": "y"}, "expected": "xy"},
    ])
    assert results == [("Pass", 1), ("Pass", 1)]


def test_wrong_result():
    [(message, score)] = run(ADD, [{"func": "add", "args": [1, 2], "expected": 4}])
    assert score == 0
    assert message.startswith("Failed: Expected 4, but got 3.")


def test_results_keep_test_order():
    results = run(ADD, [
        {"func": "add", "args": [1, 1], "expected": 2},
        {"func": "add", "args": [1, 1], "expected": 3},
        {"func": "add", "args": [2, 2], "expected": 4},
    ])
    assert [score for _, score in results] == [1, 0, 1]


def test_float_tolerance():
    assert run(ADD, [{"func": "add", "args": [0.1, 0.2], "expected": 0.3}]) == [("Pass", 1)]


def test_int_and_float_compare_equal():
    assert run(ADD, [{"func": "add", "args": [1, 1], "expected": 2.0}]) == [("Pass", 1)]


def test_bool_does_not_match_int():
    code = "def f():\n    return True\n"
    results = run(code, [
        {"func": "f", "expected": 1},
        {"func": "f", "expected": True},
    ])
    assert [score for _, score in results] == [0, 1]


def test_big_ints_compared_exactly():
    code = "def f():\n    return 10**400 + 1\n"
    results = run(code, [
        {"func": "f", "expected": 10**400 + 1},
        {"func": "f", "expected": 10**400},
    ])
    assert [score for _, score in results] == [1, 0]


def test_huge_int_vs_float_does_not_crash():
    code = "def f():\n    return 10**400\n"
    [(message, score)] = run(code, [{"func": "f", "expected": 1.5}])
    assert score == 0
    assert message.startswith("Failed")


def test_expected_exception_raised():
    code = "def f(x):\n    raise ValueError('bad')\n"
    assert run(code, [{"func": "f", "args": [1], "raises": "ValueError"}]) == [("Pass", 1)]


def test_wrong_exception_raised():
    code = "def f():\n    raise KeyError('k')\n"
    [(message, score)] = run(code, [{"func": "f", "raises": "ValueError"}])
    assert score == 0
    assert "Expected ValueError, but got KeyError" in message


def test_expected_exception_not_raised():
    [(message, score)] = run(ADD, [{"func": "add", "args": [1, 2], "raises": "ValueError"}])
    assert score == 0
    assert "Expected ValueError, but got nothing" in message


def test_unexpected_exception():
    code = "def f():\n    return 1 / 0\n"
    [(message, score)] = run(code, [{"func": "f", "expected": 1}])
    assert score == 0
    assert message.startswith("Error: ZeroDivisionError")


def test_sys_exit_in_function_is_caught():
    code = "import sys\ndef f():\n    sys.exit(0)\n"
    results = run(code, [
        {"func": "f", "expected": None},
        {"func": "f", "raises": "SystemExit"},
    ])
    assert results[0][1] == 0 and "SystemExit" in results[0][0]
    assert results[1] == ("Pass", 1)


def test_missing_function():
    [(message, score)] = run(ADD, [{"func": "subtract", "args": [1, 2], "expected": -1}])
    assert score == 0
    assert "function 'subtract' not found" in message


def test_non_callable_name():
    [(message, score)] = run("value = 3\n", [{"func": "value", "expected": 3}])
    assert score == 0
    assert "not found" in message


@pytest.mark.parametrize("bad_test", [{"args": [1]}, 5, "add", None])
def test_malformed_test_case(bad_test):
    results = run(ADD, [bad_test, {"func": "add", "args": [1, 2], "expected": 3}])
    assert results[0][1] == 0 and "malformed test case" in results[0][0]
    assert results[1] == ("Pass", 1)


def test_print_output_does_not_break_results():
    code = "def f():\n    print('noise', '[\"Pass\", 1]')\n    return 1\n"
    assert run(code, [{"func": "f", "expected": 2}])[0][1] == 0


def test_input_fails_fast_instead_of_hanging():
    code = "def f():\n    return input()\n"
    [(message, score)] = run(code, [{"func": "f", "expected": ""}], timeout=3)
    assert score == 0
    assert "EOFError" in message


def test_code_runs_with_solution_name():
    code = "def f():\n    return __name__\n"
    assert run(code, [{"func": "f", "expected": "solution"}]) == [("Pass", 1)]


def test_python_style_tests_accepted():
    code = "def f(x):\n    return x is None\n"
    results = run_harness(code, parse_tests("[{'func': 'f', 'args': (None,), 'expected': True}]"), 5)
    assert results == [("Pass", 1)]


def test_empty_test_list():
    assert run(ADD, []) == []


def test_tests_are_not_parsed_again():
    # A string inside the data that looks like a code fence must be left alone
    fenced = "```json\n[]\n```"
    assert run("def f(s):\n    return s", [{"func": "f", "args": [fenced], "expected": fenced}]) == [("Pass", 1)]


# --- run_harness: hangs and crashes ------------------------------------------

def test_hanging_test_times_out_and_others_still_run():
    code = (
        "def f(x):\n"
        "    if x == 1:\n"
        "        while True:\n"
        "            pass\n"
        "    return x\n"
    )
    results = run(code, [
        {"func": "f", "args": [0], "expected": 0},
        {"func": "f", "args": [1], "expected": 1},
        {"func": "f", "args": [2], "expected": 2},
    ], timeout=1)
    assert results[0] == ("Pass", 1)
    assert results[1][1] == 0 and results[1][0].startswith("Error: Timeout after 1s")
    assert results[2] == ("Pass", 1)


def test_crashing_test_is_recorded_and_harness_resumes():
    code = (
        "import os\n"
        "def f(x):\n"
        "    if x == 1:\n"
        "        os._exit(3)\n"
        "    return x\n"
    )
    results = run(code, [
        {"func": "f", "args": [0], "expected": 0},
        {"func": "f", "args": [1], "expected": 1},
        {"func": "f", "args": [2], "expected": 2},
    ])
    assert results[0] == ("Pass", 1)
    assert results[1][1] == 0 and results[1][0].startswith("Error: Harness crashed")
    assert results[2] == ("Pass", 1)


def test_last_test_crashing():
    code = "import os\ndef f():\n    os._exit(1)\n"
    [(message, score)] = run(code, [{"func": "f", "expected": 1}])
    assert score == 0
    assert "Harness crashed" in message


# --- run_harness: module-level failures --------------------------------------

def test_import_error_fails_every_test():
    code = "raise RuntimeError('broken module')\ndef f():\n    return 1\n"
    results = run(code, [{"func": "f", "expected": 1}] * 3)
    assert len(results) == 3
    for message, score in results:
        assert score == 0
        assert "code failed on import (RuntimeError: broken module)" in message


def test_syntax_error_fails_every_test():
    results = run("def f(:\n", [{"func": "f"}, {"func": "f"}])
    assert len(results) == 2
    assert all(score == 0 and "SyntaxError" in msg for msg, score in results)


def test_sys_exit_on_import_fails_every_test():
    results = run("import sys\nsys.exit(0)\n", [{"func": "f"}, {"func": "f"}])
    assert len(results) == 2
    assert all(score == 0 and "SystemExit" in msg for msg, score in results)


def test_import_hang_fails_every_test():
    results = run("while True:\n    pass\n", [{"func": "f"}, {"func": "f"}], timeout=1)
    assert len(results) == 2
    assert all(score == 0 and "timeout after 1s" in msg for msg, score in results)


def test_import_hard_crash_fails_every_test():
    results = run("import os\nos._exit(2)\n", [{"func": "f"}, {"func": "f"}])
    assert len(results) == 2
    assert all(score == 0 and "code failed on import" in msg for msg, score in results)


def test_temp_files_do_not_leak_into_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    run(ADD, [{"func": "add", "args": [1, 2], "expected": 3}])
    assert list(tmp_path.iterdir()) == []


# --- fail_fast -----------------------------------------------------------------

FAIL_FAST_TESTS = [
    {"func": "f", "args": [1], "expected": 1},
    {"func": "f", "args": [2], "expected": 99},
    {"func": "f", "args": [3], "expected": 3},
]


def test_fail_fast_stops_at_first_failure():
    results = run_harness("def f(x):\n    return x", FAIL_FAST_TESTS, 5, fail_fast=True)
    assert [score for _, score in results] == [1, 0]


def test_without_fail_fast_runs_everything():
    results = run_harness("def f(x):\n    return x", FAIL_FAST_TESTS, 5)
    assert [score for _, score in results] == [1, 0, 1]


def test_fail_fast_all_pass_runs_everything():
    tests = [FAIL_FAST_TESTS[0], FAIL_FAST_TESTS[2]]
    results = run_harness("def f(x):\n    return x", tests, 5, fail_fast=True)
    assert [score for _, score in results] == [1, 1]


def test_fail_fast_stops_after_a_timeout():
    code = "def f(x):\n    while x == 2:\n        pass\n    return x"
    results = run_harness(code, FAIL_FAST_TESTS, 1, fail_fast=True)
    assert [score for _, score in results] == [1, 0]
    assert "Timeout" in results[1][0]


# --- the timeout is per test ---------------------------------------------------

@pytest.mark.parametrize("fail_fast", [False, True])
def test_timeout_is_per_test_not_per_run(fail_fast):
    code = "import time\ndef f():\n    time.sleep(0.45)\n    return 1"
    tests = [{"func": "f", "expected": 1}] * 5  # 2.25s in total, each well under the limit
    assert run_harness(code, tests, 1, fail_fast) == [("Pass", 1)] * 5


def test_import_time_is_not_charged_to_the_first_test():
    code = "import time\ntime.sleep(0.6)\ndef f():\n    time.sleep(0.6)\n    return 1"
    assert run(code, [{"func": "f", "expected": 1}], timeout=1) == [("Pass", 1)]


def test_fake_progress_cannot_postpone_the_timeout_forever():
    code = (
        "import time\n"
        "def f():\n"
        "    while True:\n"
        "        with open('result.txt', 'a') as file:\n"
        "            file.write('x')\n"
        "        time.sleep(0.01)\n"
    )
    started = time.monotonic()
    [(message, score)] = run(code, [{"func": "f", "expected": 1}], timeout=1)
    assert score == 0 and "Timeout" in message
    assert time.monotonic() - started < 5


# --- hostile or messy output ---------------------------------------------------

@pytest.mark.parametrize("stream", ["stdout", "stderr"])
def test_non_utf8_output(stream):
    code = f"import sys\ndef f():\n    sys.{stream}.buffer.write(b'\\xff')\n    return 1"
    assert run(code, [{"func": "f", "expected": 1}]) == [("Pass", 1)]


def test_non_utf8_output_before_a_crash():
    code = "import os\ndef f():\n    os.write(2, b'bad \\xff')\n    os._exit(1)"
    [(message, score)] = run(code, [{"func": "f", "expected": 1}])
    assert score == 0 and "Harness crashed" in message


def test_unicode_output():
    code = "def f():\n    print('caf\u00e9 \u2713')\n    return '\u2713'"
    assert run(code, [{"func": "f", "expected": "\u2713"}]) == [("Pass", 1)]


def test_corrupted_result_file():
    code = "def f():\n    open('result.txt', 'w').write('junk\\n')\n    return 1"
    results = run(code, [{"func": "f", "expected": 1}] * 2)
    assert [score for _, score in results] == [0, 0]


def test_corrupted_import_error_file():
    code = "import os\nopen('import_error.txt', 'wb').write(b'\\xff')\nos._exit(1)"
    [(message, score)] = run(code, [{"func": "f", "expected": 1}])
    assert score == 0 and "code failed on import" in message


def test_deleting_the_results_cannot_restart_forever():
    code = (
        "import os\n"
        "def f():\n"
        "    if os.path.exists('result.txt'):\n"
        "        os.remove('result.txt')\n"
        "    os._exit(1)\n"
    )
    results = run(code, [{"func": "f", "expected": 1}] * 3)
    assert [score for _, score in results] == [0, 0, 0]


# --- secrets -------------------------------------------------------------------

@pytest.mark.parametrize("name", ["API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "ANY_OTHER_SECRET"])
def test_environment_secrets_are_not_passed_to_the_code(monkeypatch, name):
    monkeypatch.setenv(name, "not-for-the-child")
    code = f"import os\ndef f():\n    return os.environ.get({name!r})"
    assert run(code, [{"func": "f", "expected": None}]) == [("Pass", 1)]


# --- failure messages ----------------------------------------------------------

@pytest.mark.parametrize("ending, outcome", [
    ("return 5", {"expected": 6}),
    ("return 5", {"raises": "ValueError"}),
    ("raise KeyError()", {"expected": 6}),
    ("raise KeyError()", {"raises": "ValueError"}),
])
def test_message_shows_arguments_from_before_the_call(ending, outcome):
    code = f"def f(items):\n    items.clear()\n    {ending}"
    [(message, score)] = run(code, [{"func": "f", "args": [[1, 2, 3]], **outcome}])
    assert score == 0 and "[1, 2, 3]" in message


# --- comparing results with JSON expectations ----------------------------------

@pytest.mark.parametrize("returned, expected", [
    ("(1, 2)", [1, 2]),
    ("[(1, 2), (3, 4)]", [[1, 2], [3, 4]]),
    ("()", []),
    ("{1: 2}", {"1": 2}),
    ("{1.5: 'a', True: 'b', None: 'c'}", {"1.5": "a", "true": "b", "null": "c"}),
    ("{'a': (1, {2: 3})}", {"a": [1, {"2": 3}]}),
    ("[0.1 + 0.2]", [0.3]),
    ("{'a': [0.1 + 0.2]}", {"a": [0.3]}),
    ("__import__('collections').Counter('aab')", {"a": 2, "b": 1}),
])
def test_equivalent_results_match(returned, expected):
    code = f"def f():\n    return {returned}"
    assert run(code, [{"func": "f", "expected": expected}]) == [("Pass", 1)]


@pytest.mark.parametrize("returned, expected", [
    ("[True]", [1]),
    ("{'a': 1}", {"a": True}),
    ("(1, 2, 3)", [1, 2]),
    ("[1]", [1, 2]),
    ("[2, 1]", [1, 2]),
    ("'ab'", ["a", "b"]),
    ("{1, 2}", [1, 2]),
    ("{1: 2}", {"1": 3}),
    ("{(1, 2): 3}", {"1": 3}),
    ("{1: 'a', '1': 'a'}", {"1": "a"}),  # two different keys, not one
])
def test_different_results_do_not_match(returned, expected):
    code = f"def f():\n    return {returned}"
    assert run(code, [{"func": "f", "expected": expected}])[0][1] == 0


def test_test_without_expected_or_raises_is_malformed():
    [(message, score)] = run("def f():\n    pass", [{"func": "f"}])
    assert score == 0 and "malformed test case" in message


def test_explicit_null_expected():
    assert run("def f():\n    pass", [{"func": "f", "expected": None}]) == [("Pass", 1)]
