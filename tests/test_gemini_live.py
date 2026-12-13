"""Smoke tests against the real Gemini API.

Skipped by default. Run them with:
    RUN_LIVE_TESTS=1 python3 -m pytest -m live

They use your API_KEY from .env and a little of your quota. They only check
that real calls work end to end, not what the model says, since that varies.
"""
import ast
import os

import pytest

from code_parser import extract_python_code_from_response
from gemini_response import get_gemini_response

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.getenv("RUN_LIVE_TESTS") != "1",
                       reason="set RUN_LIVE_TESTS=1 to call the real Gemini API"),
]


def test_real_api_returns_text():
    response = get_gemini_response("Reply with the single word OK.")
    assert isinstance(response, str)
    assert response.strip()


def test_real_api_code_can_be_extracted_and_parsed():
    code = extract_python_code_from_response(
        "Write a Python function add(a, b) that returns a + b. "
        "Reply with only the code in a ```python fenced block."
    )
    assert code is not None, "no Python code block found in the real response"
    tree = ast.parse(code)
    assert any(isinstance(node, ast.FunctionDef) and node.name == "add" for node in ast.walk(tree))
