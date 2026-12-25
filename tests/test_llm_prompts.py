import json

import pytest

import llm_prompts
from code_cleaner import CleanError
from llm_prompts import code_and_tests, generate_code, generate_game_code

GOOD = "def double(n):\n    result = 0\n    for _ in range(2):\n        result += n\n    return result"
TESTS = json.dumps([{"func": "double", "args": [2], "expected": 4}])
TASK = {"func": "double", "signature": "double(n)", "description": "returns n times two"}


def fenced(code):
    return f"Here you go:\n```python\n{code}\n```"


@pytest.fixture
def replies(monkeypatch):
    """Make the model give each reply in turn; returns the prompts it was sent."""
    def install(*texts):
        prompts, remaining = [], list(texts)

        def respond(prompt):
            prompts.append(prompt)
            reply = remaining.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply
        monkeypatch.setattr(llm_prompts, "get_gemini_response", respond)
        return prompts
    return install


# --- generate_code -------------------------------------------------------------

def test_prompt_is_forwarded(replies):
    prompts = replies(fenced("x = 1"))
    assert generate_code(TASK) == "x = 1\n"
    assert prompts == [llm_prompts.build_code_prompt(TASK["signature"], TASK["description"])]


def test_errors_from_model_propagate(replies):
    replies(RuntimeError("API_KEY is not set"))
    with pytest.raises(RuntimeError, match="API_KEY"):
        generate_code(TASK)


def test_reply_without_code(replies):
    replies("I can't help with that.")
    assert generate_code(TASK) is None


# --- generate_game_code --------------------------------------------------------

def test_game_code_is_cleaned(replies):
    replies(fenced('def double(n):\n    """doc"""\n' + GOOD.split("\n", 1)[1] + "\nprint(double(2))"))
    assert generate_game_code(TASK) == GOOD


def test_game_code_retries_until_length_fits(replies):
    replies(fenced("def double(n):\n    return n * 2"), "no code here", fenced(GOOD))
    assert generate_game_code(TASK) == GOOD


def test_game_code_gives_up(replies):
    replies(*[fenced("def double(n):\n    return n * 2")] * 3)
    with pytest.raises(CleanError, match="2 lines, expected 5-15"):
        generate_game_code(TASK)


def test_game_prompt_states_the_limits():
    assert "between 5 and 15 lines" in llm_prompts.build_game_code_prompt("double(n)", "returns n times two")


# --- code_and_tests ------------------------------------------------------------

@pytest.mark.parametrize("write_code, code", [(generate_code, GOOD + "\n"), (generate_game_code, GOOD)])
def test_code_and_tests(monkeypatch, replies, write_code, code):
    monkeypatch.setattr(llm_prompts, "load_tasks", lambda: [TASK])
    prompts = replies(fenced(GOOD), TESTS)
    assert list(code_and_tests(write_code)) == [(TASK, code, TESTS, None)]
    assert prompts[1] == llm_prompts.build_test_prompt(TASK["signature"], TASK["description"], TASK["func"])


def test_failed_task_does_not_stop_the_others(monkeypatch, replies):
    failing = {**TASK, "func": "failing"}
    monkeypatch.setattr(llm_prompts, "load_tasks", lambda: [failing, TASK])
    replies(RuntimeError("down"), fenced(GOOD), TESTS)
    assert list(code_and_tests(generate_code)) == [
        (failing, None, None, "RuntimeError: down"),
        (TASK, GOOD + "\n", TESTS, None),
    ]


def test_no_tests_are_requested_for_unusable_code(monkeypatch, replies):
    monkeypatch.setattr(llm_prompts, "load_tasks", lambda: [TASK])
    prompts = replies("no code", "no code", "no code")
    [(task, code, tests, error)] = code_and_tests(generate_game_code)
    assert code is None and "CleanError" in error
    assert len(prompts) == 3


def test_test_prompt_rules_out_ambiguous_cases():
    prompt = llm_prompts.build_test_prompt("f(x)", "returns any match", "f")
    assert "more than one correct answer" in prompt
