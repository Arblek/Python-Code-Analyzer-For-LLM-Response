import json

import pytest

import grader
from grader import grade

ADD = "def add(a, b):\n    return a + b\n"


def make_tests(*cases):
    return json.dumps(list(cases))


def test_all_tests_pass():
    tests = make_tests(
        {"func": "add", "args": [1, 2], "expected": 3},
        {"func": "add", "args": [0, 0], "expected": 0},
    )
    assert grade(ADD, tests) == (100.0, 2, 2, [])


def test_partial_pass():
    tests = make_tests(
        {"func": "add", "args": [1, 2], "expected": 3},
        {"func": "add", "args": [1, 2], "expected": 4},
        {"func": "add", "args": [2, 2], "expected": 4},
        {"func": "missing", "expected": 1},
    )
    final_grade, total, passed, failed = grade(ADD, tests)
    assert (final_grade, total, passed) == (50.0, 4, 2)
    assert len(failed) == 2
    assert failed[0].startswith("Failed: Expected 4, but got 3.")
    assert "function 'missing' not found" in failed[1]


def test_all_fail():
    tests = make_tests({"func": "add", "args": [1, 2], "expected": 0})
    final_grade, total, passed, failed = grade(ADD, tests)
    assert (final_grade, total, passed) == (0.0, 1, 0)
    assert len(failed) == 1


def test_grade_is_a_float_percentage():
    tests = make_tests(
        {"func": "add", "args": [1, 2], "expected": 3},
        {"func": "add", "args": [1, 2], "expected": 0},
        {"func": "add", "args": [1, 2], "expected": 0},
    )
    final_grade, *_ = grade(ADD, tests)
    assert final_grade == pytest.approx(100 / 3)


def test_python_style_and_fenced_tests_are_accepted():
    tests = "```python\n[{'func': 'add', 'args': (1, 2), 'expected': 3}]\n```"
    assert grade(ADD, tests) == (100.0, 1, 1, [])


def test_single_test_dict():
    assert grade(ADD, '{"func": "add", "args": [1, 2], "expected": 3}') == (100.0, 1, 1, [])


@pytest.mark.parametrize("tests", ["not tests", "42", "[1, 2", "[{'expected': {1, 2}}]"])
def test_unparseable_tests(tests):
    final_grade, total, passed, failed = grade(ADD, tests)
    assert (final_grade, total, passed) == (0.0, 0, 0)
    assert len(failed) == 1
    assert failed[0].startswith("Could not parse the tests: ")


def test_no_tests():
    assert grade(ADD, "[]") == (0.0, 0, 0, ["No tests to run"])


def test_unparseable_or_empty_tests_do_not_run_code(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("run_harness should not be called")
    monkeypatch.setattr(grader, "run_harness", fail)
    grade(ADD, "nope")
    grade(ADD, "[]")


def test_import_error_counts_every_test_as_failed():
    tests = make_tests({"func": "add", "expected": 1}, {"func": "add", "expected": 2})
    final_grade, total, passed, failed = grade("raise ImportError('x')\n", tests)
    assert (final_grade, total, passed) == (0.0, 2, 0)
    assert all("code failed on import" in msg for msg in failed)


def test_timeout_is_passed_to_harness(monkeypatch):
    seen = {}

    def fake_run_harness(code, tests, timeout):
        seen["timeout"] = timeout
        return [("Pass", 1)]

    monkeypatch.setattr(grader, "run_harness", fake_run_harness)
    grade(ADD, '[{"func": "add"}]', timeout=7)
    assert seen["timeout"] == 7


def test_default_timeout_is_5(monkeypatch):
    seen = {}

    def fake_run_harness(code, tests, timeout):
        seen["timeout"] = timeout
        return [("Pass", 1)]

    monkeypatch.setattr(grader, "run_harness", fake_run_harness)
    grade(ADD, '[{"func": "add"}]')
    assert seen["timeout"] == 5


def test_hanging_test_uses_timeout():
    code = "def f():\n    while True:\n        pass\n"
    final_grade, total, passed, failed = grade(code, '[{"func": "f", "expected": 1}]', timeout=1)
    assert (final_grade, total, passed) == (0.0, 1, 0)
    assert "Timeout after 1s" in failed[0]
