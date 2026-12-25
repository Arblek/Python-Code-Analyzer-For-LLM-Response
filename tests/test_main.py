import json
import subprocess
import sys
from pathlib import Path

import pytest

import main

TASK = {"func": "inc", "signature": "inc(x)", "description": "returns x plus one"}
CODE = "def inc(x):\n    return x + 1\n"


def expecting(value):
    return json.dumps([{"func": "inc", "args": [1], "expected": value}])


def test_importing_main_does_nothing():
    root = Path(main.__file__).parent
    child = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import main", str(root)],
                           capture_output=True, text=True, timeout=30)
    assert (child.returncode, child.stdout) == (0, "")


@pytest.mark.parametrize("code, tests, error, shown", [
    (CODE, expecting(2), None, "Tests grade: 100.0"),
    (CODE, expecting(3), None, "FAILED TESTS"),
    (CODE, "not tests {", None, "Could not parse the tests"),
    (CODE, "[]", None, "No tests to run"),
    (None, expecting(2), None, "No Python code block found"),
    ("while True:\n    pass", expecting(2), None, "THE CODE IS BROKEN"),
    (None, None, "RuntimeError: down", "TASK SKIPPED"),
])
def test_report(monkeypatch, capsys, code, tests, error, shown):
    monkeypatch.setattr(main, "code_and_tests", lambda write_code: [(TASK, code, tests, error)])
    main.main()
    assert shown in capsys.readouterr().out
