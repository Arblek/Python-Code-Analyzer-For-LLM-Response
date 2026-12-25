import pytest

import grader
from grader import GradeReport, grade
from runner import parse_tests
from settings import TEST_TIMEOUT

ADD = "def add(a, b):\n    return a + b\n"


def test_all_tests_pass():
    report = grade(ADD, [
        {"func": "add", "args": [1, 2], "expected": 3},
        {"func": "add", "args": [0, 0], "expected": 0},
    ])
    assert report == GradeReport(total=2, passed=2)
    assert report.all_passed and report.score == 100.0


def test_partial_pass():
    report = grade(ADD, [
        {"func": "add", "args": [1, 2], "expected": 3},
        {"func": "add", "args": [1, 2], "expected": 4},
        {"func": "add", "args": [2, 2], "expected": 4},
        {"func": "missing", "expected": 1},
    ])
    assert (report.score, report.total, report.passed) == (50.0, 4, 2)
    assert not report.all_passed
    assert len(report.failures) == 2
    assert report.failures[0].startswith("Failed: Expected 4, but got 3.")
    assert "function 'missing' not found" in report.failures[1]


def test_all_fail():
    report = grade(ADD, [{"func": "add", "args": [1, 2], "expected": 0}])
    assert (report.score, report.total, report.passed) == (0.0, 1, 0)
    assert len(report.failures) == 1


def test_score_is_a_float_percentage():
    assert GradeReport(total=3, passed=1).score == pytest.approx(100 / 3)


def test_python_style_and_fenced_tests_are_accepted():
    tests = parse_tests("```python\n[{'func': 'add', 'args': (1, 2), 'expected': 3}]\n```")
    assert grade(ADD, tests) == GradeReport(total=1, passed=1)


def test_single_test_dict():
    tests = parse_tests('{"func": "add", "args": [1, 2], "expected": 3}')
    assert grade(ADD, tests) == GradeReport(total=1, passed=1)


def test_no_tests_is_not_a_pass():
    report = grade(ADD, [])
    assert report == GradeReport(failures=("No tests to run",))
    assert report.score == 0.0 and not report.all_passed


def test_no_tests_does_not_run_code(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("run_harness should not be called")
    monkeypatch.setattr(grader, "run_harness", fail)
    grade(ADD, [])


def test_import_error_counts_every_test_as_failed():
    report = grade("raise ImportError('x')\n", [{"func": "add", "expected": 1}, {"func": "add", "expected": 2}])
    assert (report.score, report.total, report.passed) == (0.0, 2, 0)
    assert all("code failed on import" in message for message in report.failures)


@pytest.mark.parametrize("options, expected", [({"timeout": 7}, 7), ({}, TEST_TIMEOUT)])
def test_timeout_is_passed_to_harness(monkeypatch, options, expected):
    seen = {}

    def fake_run_harness(code, tests, timeout):
        seen["timeout"] = timeout
        return [("Pass", 1)]

    monkeypatch.setattr(grader, "run_harness", fake_run_harness)
    grade(ADD, [{"func": "add"}], **options)
    assert seen["timeout"] == expected


def test_default_timeout_is_5():
    assert TEST_TIMEOUT == 5


def test_hanging_test_uses_timeout():
    report = grade("def f():\n    while True:\n        pass\n", [{"func": "f", "expected": 1}], timeout=1)
    assert (report.score, report.total, report.passed) == (0.0, 1, 0)
    assert "Timeout after 1s" in report.failures[0]
