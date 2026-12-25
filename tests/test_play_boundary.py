"""Playing must never execute code, call the LLM or see the API key."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

PROBE = """
import sys
sys.path.insert(0, sys.argv[1])

FORBIDDEN = {"google", "dotenv", "runner", "grader", "mutator", "pool_builder", "llm_prompts", "gemini_response"}

import pool_store
import session

task = {"func": "f", "signature": "f(x)", "description": "d", "code": "def f(x):\\n    return x", "tests": [],
        "bugs": [{"code": "def f(x):\\n    return 0", "lines": [2], "change": "c", "failure": "failed"}]}
task["bugs_for"] = pool_store.fingerprint(task)

def no_execution(event, args):
    if event in ("exec", "compile", "subprocess.Popen", "os.system", "os.exec", "os.posix_spawn"):
        print("executed:", event)
        raise RuntimeError(event)

game = session.GameSession([task])
sys.addaudithook(no_execution)
for _ in range(100):
    game.answer(game.next_round().number, True)
print("loaded:", sorted(FORBIDDEN & set(sys.modules)))
"""


def test_playing_runs_no_code_and_imports_no_builder():
    child = subprocess.run([sys.executable, "-c", PROBE, str(ROOT)], capture_output=True, text=True, timeout=30)
    assert child.stdout.strip() == "loaded: []", child.stderr


def test_terminal_game_does_not_import_the_builder():
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import game; "
            "print(sorted({'runner', 'pool_builder', 'gemini_response'} & set(sys.modules)))")
    child = subprocess.run([sys.executable, "-c", code, str(ROOT)], capture_output=True, text=True, timeout=30)
    assert child.stdout.strip() == "[]", child.stderr
