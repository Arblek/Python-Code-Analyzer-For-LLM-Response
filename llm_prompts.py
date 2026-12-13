import json
from pathlib import Path
from code_parser import extract_python_code_from_response
from gemini_response import get_gemini_response

# Resolve next to this file, so `python path/to/main.py` works from any directory
PROMPT_FILE = Path(__file__).resolve().parent / "prompt.json"

def code_prompt_and_tests():
    """Yield (func_name, code, tests, error) one task at a time.

    A failed API call for one task yields an error for that task instead of
    crashing the whole run, and results can be shown as soon as they arrive."""
    with open(PROMPT_FILE, encoding="utf-8") as file:
        spec = json.load(file)

    for task in spec:
        sign = task["signature"]
        des = task["description"]
        func = task["func"]

        prompt_code = (
            f"Write a Python function {sign} that {des}. "
            f"Return it in a single ```python code block."
        )

        prompt_test = f"""You are writing test cases for a Python function. You will not see the implementation.
Function: {sign}, which {des}.

Return ONLY a JSON array. Each item must have "func" and "args", plus either
"expected" or "raises" (an exception class name). Use only JSON-serializable values.
Do not include explanations.

Example item format: {{"func": "{func}", "args": [<arguments>], "expected": <return value>}}

Write at least 10 cases covering typical inputs and the edge cases that matter for this
function (for example empty values, zero, negatives, boundaries, or long inputs, where relevant).
Only test behaviour the description states: use "raises" only for errors the description
says the function raises, and do not invent behaviour for inputs the description does not cover."""

        try:
            code = extract_python_code_from_response(prompt_code)
            tests = get_gemini_response(prompt_test)
        except Exception as e:
            yield func, None, None, f"{type(e).__name__}: {e}"
            continue

        yield func, code, tests, None
