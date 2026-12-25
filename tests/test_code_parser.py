import pytest

from code_parser import extract_python_code


@pytest.mark.parametrize("fence", ["```python", "```py", "```", "```Python", "```PY", "```python  "])
def test_extracts_code_from_supported_fences(fence):
    text = f"Here is the code:\n{fence}\ndef f():\n    return 1\n```\nHope it helps!"
    assert extract_python_code(text) == "def f():\n    return 1\n"


def test_returns_only_first_code_block():
    text = "```python\nfirst = 1\n```\nAlternatively:\n```python\nsecond = 2\n```"
    assert extract_python_code(text) == "first = 1\n"


def test_no_code_block_returns_none():
    text = "I can't help with that."
    assert extract_python_code(text) is None


def test_unclosed_fence_returns_none():
    text = "```python\nx = 1\n"
    assert extract_python_code(text) is None


def test_other_language_fence_is_ignored():
    text = "```javascript\nlet x = 1;\n```"
    assert extract_python_code(text) is None


def test_skips_other_language_and_finds_python():
    text = "Run:\n```bash\npip install x\n```\nThen:\n```python\nimport x\n```"
    assert extract_python_code(text) == "import x\n"


def test_inline_fence_without_newline_is_ignored():
    text = "```python x = 1```"
    assert extract_python_code(text) is None


def test_empty_code_block():
    text = "```python\n```"
    assert extract_python_code(text) == ""


def test_backticks_inside_code_do_not_end_block():
    # Only a fence at the start of a line closes the block
    code = "def m():\n    return '```'\n"
    text = f"```python\n{code}```"
    assert extract_python_code(text) == code


def test_untagged_block_after_other_language():
    text = "```json\n{}\n```\ntext\n```\nx = 1\n```"
    assert extract_python_code(text) == "x = 1\n"


def test_prose_between_non_python_blocks_is_not_code():
    text = "```bash\nls\n```\nsome prose\n```text\nmore\n```"
    assert extract_python_code(text) is None


def test_indented_fence():
    text = "1. Do this:\n   ```python\n   x = 1\n   ```"
    assert extract_python_code(text) == "x = 1\n"


def test_preserves_indentation():
    code = "class A:\n\n    def m(self):\n        return 1\n"
    text = f"```python\n{code}```"
    assert extract_python_code(text) == code


def test_crlf_line_endings():
    text = "```python\r\nx = 1\r\n```"
    assert extract_python_code(text) == "x = 1\n"


@pytest.mark.parametrize("indent", ["   ", "\t", "      "])
def test_indented_block_is_dedented(indent):
    lines = ["def f(x):", "    if x:", "        return 1", "", "    return 0"]
    block = "\n".join(indent + line if line else "" for line in lines)
    text = f"1. Do this:\n{indent}```python\n{block}\n{indent}```"
    assert extract_python_code(text) == "\n".join(lines) + "\n"


def test_indented_block_with_crlf_and_a_blank_line():
    text = "  ```python\r\n  a = 1\r\n\r\n  b = 2\r\n  ```"
    assert extract_python_code(text) == "a = 1\n\nb = 2\n"
