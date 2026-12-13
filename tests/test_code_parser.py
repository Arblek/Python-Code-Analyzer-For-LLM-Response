import pytest

import code_parser
from code_parser import extract_python_code_from_response


@pytest.fixture
def respond(monkeypatch):
    """Make the mocked model reply with the given text; records the prompts it got."""
    prompts = []

    def set_response(text):
        def fake_get_gemini_response(prompt):
            prompts.append(prompt)
            return text
        monkeypatch.setattr(code_parser, "get_gemini_response", fake_get_gemini_response)
        return prompts

    return set_response


def test_prompt_is_forwarded(respond):
    prompts = respond("```python\nx = 1\n```")
    extract_python_code_from_response("write x = 1")
    assert prompts == ["write x = 1"]


@pytest.mark.parametrize("fence", ["```python", "```py", "```", "```Python", "```PY", "```python  "])
def test_extracts_code_from_supported_fences(respond, fence):
    respond(f"Here is the code:\n{fence}\ndef f():\n    return 1\n```\nHope it helps!")
    assert extract_python_code_from_response("p") == "def f():\n    return 1\n"


def test_returns_only_first_code_block(respond):
    respond("```python\nfirst = 1\n```\nAlternatively:\n```python\nsecond = 2\n```")
    assert extract_python_code_from_response("p") == "first = 1\n"


def test_no_code_block_returns_none(respond):
    respond("I can't help with that.")
    assert extract_python_code_from_response("p") is None


def test_unclosed_fence_returns_none(respond):
    respond("```python\nx = 1\n")
    assert extract_python_code_from_response("p") is None


def test_other_language_fence_is_ignored(respond):
    respond("```javascript\nlet x = 1;\n```")
    assert extract_python_code_from_response("p") is None


def test_skips_other_language_and_finds_python(respond):
    respond("Run:\n```bash\npip install x\n```\nThen:\n```python\nimport x\n```")
    assert extract_python_code_from_response("p") == "import x\n"


def test_inline_fence_without_newline_is_ignored(respond):
    respond("```python x = 1```")
    assert extract_python_code_from_response("p") is None


def test_empty_code_block(respond):
    respond("```python\n```")
    assert extract_python_code_from_response("p") == ""


def test_backticks_inside_code_do_not_end_block(respond):
    # Only a fence at the start of a line closes the block
    code = "def m():\n    return '```'\n"
    respond(f"```python\n{code}```")
    assert extract_python_code_from_response("p") == code


def test_untagged_block_after_other_language(respond):
    respond("```json\n{}\n```\ntext\n```\nx = 1\n```")
    assert extract_python_code_from_response("p") == "x = 1\n"


def test_prose_between_non_python_blocks_is_not_code(respond):
    respond("```bash\nls\n```\nsome prose\n```text\nmore\n```")
    assert extract_python_code_from_response("p") is None


def test_indented_fence(respond):
    respond("1. Do this:\n   ```python\n   x = 1\n   ```")
    assert extract_python_code_from_response("p") == "   x = 1\n"


def test_preserves_indentation(respond):
    code = "class A:\n\n    def m(self):\n        return 1\n"
    respond(f"```python\n{code}```")
    assert extract_python_code_from_response("p") == code


def test_crlf_line_endings(respond):
    respond("```python\r\nx = 1\r\n```")
    assert extract_python_code_from_response("p") == "x = 1\r\n"


def test_errors_from_model_propagate(monkeypatch):
    def boom(prompt):
        raise RuntimeError("API_KEY is not set")
    monkeypatch.setattr(code_parser, "get_gemini_response", boom)
    with pytest.raises(RuntimeError, match="API_KEY"):
        extract_python_code_from_response("p")
