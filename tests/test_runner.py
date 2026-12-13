import json

import pytest

from runner import (
    _append_result,
    _last_line,
    _load_json_test,
    _read_results,
    _strip_code_fence,
    run_harness,
)


def run(code, tests, timeout=5):
    """Run the harness with tests given as Python objects."""
    return run_harness(code, json.dumps(tests), timeout)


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


# --- _load_json_test ---------------------------------------------------------

def test_load_json_list():
    tests = _load_json_test('[{"func": "add", "args": [1, 2], "expected": 3}]')
    assert tests == [{"func": "add", "args": [1, 2], "expected": 3}]


def test_load_python_literal_fallback():
    text = "[{'func': 'f', 'args': (1, None), 'expected': True}]"
    # Tuples become lists after the JSON round-trip
    assert _load_json_test(text) == [{"func": "f", "args": [1, None], "expected": True}]


def test_load_single_dict_is_wrapped():
    assert _load_json_test('{"func": "f"}') == [{"func": "f"}]


def test_load_fenced_json():
    assert _load_json_test('```json\n[{"func": "f"}]\n```') == [{"func": "f"}]


def test_load_empty_list():
    assert _load_json_test("[]") == []


@pytest.mark.parametrize("text, error", [
    ('"just a string"', ValueError),
    ("42", ValueError),
    ("[{'func': 'f', 'expected': {1, 2}}]", TypeError),  # sets aren't JSON
    ("not json at all", (ValueError, SyntaxError)),
    ("[1, 2", (ValueError, SyntaxError)),
])
def test_load_rejects_unusable_input(text, error):
    with pytest.raises(error):
        _load_json_test(text)


# --- result file helpers -----------------------------------------------------

def test_read_results_missing_file(tmp_path):
    assert _read_results(tmp_path / "nope.txt") == []


def test_append_and_read_results_roundtrip(tmp_path):
    result_file = tmp_path / "result.txt"
    _append_result(result_file, "Pass", 1)
    _append_result(result_file, "multi\nline message", 0)
    assert _read_results(result_file) == [("Pass", 1), ("multi\nline message", 0)]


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
    results = run_harness(code, "[{'func': 'f', 'args': (None,), 'expected': True}]", 5)
    assert results == [("Pass", 1)]


def test_empty_test_list():
    assert run(ADD, []) == []


def test_unparseable_tests_raise():
    with pytest.raises((ValueError, SyntaxError)):
        run_harness(ADD, "definitely not tests", 5)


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
