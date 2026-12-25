import json
from pathlib import Path
from code_parser import extract_python_code
from code_cleaner import MAX_LINES, MIN_LINES, CleanError, clean, count_lines, is_valid_length
from gemini_response import get_gemini_response

# Resolve next to this file, so `python path/to/main.py` works from any directory
PROMPT_FILE = Path(__file__).resolve().parent / "prompt.json"


def load_tasks():
    with open(PROMPT_FILE, encoding="utf-8") as file:
        return json.load(file)


def build_code_prompt(sign, des):
    return (
        f"Write a Python function {sign} that {des}. "
        f"Return it in a single ```python code block."
    )


def build_game_code_prompt(sign, des):
    return (
        f"Write a Python function {sign} that {des}. "
        f"The function must be between {MIN_LINES} and {MAX_LINES} lines long, including the def line. "
        f"Write clear step-by-step code with plain loops and conditions rather than one-liners. "
        f"Put all the logic inside this one function. Do not write comments, docstrings, "
        f"type hints, example usage, prints or tests. "
        f"Return only the function (and any imports it needs) in a single ```python code block."
    )


def build_test_prompt(sign, des, func):
    return f"""You are writing test cases for a Python function. You will not see the implementation.
Function: {sign}, which {des}.

Return ONLY a JSON array. Each item must have "func" and "args", plus either
"expected" or "raises" (an exception class name). Use only JSON-serializable values.
Do not include explanations.

Example item format: {{"func": "{func}", "args": [<arguments>], "expected": <return value>}}

Write at least 10 cases covering typical inputs and the edge cases that matter for this
function (for example empty values, zero, negatives, boundaries, or long inputs, where relevant).
Only test behaviour the description states: use "raises" only for errors the description
says the function raises, and do not invent behaviour for inputs the description does not cover.
Never write a case whose input has more than one correct answer under the description."""


def generate_code(task):
    """Ask for the task's function. Return its code, or None if the reply has none."""
    prompt = build_code_prompt(task["signature"], task["description"])
    return extract_python_code(get_gemini_response(prompt))


def generate_game_code(task, attempts=3):
    """Ask for the task's function until the cleaned code is MIN_LINES-MAX_LINES
    lines long. Return the cleaned code; raise CleanError if every attempt fails."""
    prompt = build_game_code_prompt(task["signature"], task["description"])
    problem = "no attempts made"
    for _ in range(attempts):
        try:
            code = clean(extract_python_code(get_gemini_response(prompt)), task["func"])
        except CleanError as e:
            problem = str(e)
            continue
        if is_valid_length(code):
            return code
        problem = f"{count_lines(code)} lines, expected {MIN_LINES}-{MAX_LINES}"
    raise CleanError(f"No usable code after {attempts} attempts (last: {problem})")


def code_and_tests(write_code):
    """Yield (task, code, tests, error) one task at a time, with the code from write_code(task).

    A failure in one task yields an error for that task instead of crashing the
    whole run, and results can be shown as soon as they arrive. Tests are only
    requested once the code is written, to save API calls."""
    for task in load_tasks():
        try:
            code = write_code(task)
            tests = get_gemini_response(
                build_test_prompt(task["signature"], task["description"], task["func"]))
        except Exception as e:
            yield task, None, None, f"{type(e).__name__}: {e}"
            continue

        yield task, code, tests, None
