import pytest

from code_cleaner import CleanError, clean, count_lines, is_valid_length


def test_strips_comments_docstrings_and_extra_code():
    code = '''"""Module doc."""
import math

def area(r):
    """Circle area."""
    # pi times r squared
    return math.pi * r ** 2

print(area(2))
if __name__ == "__main__":
    area(3)
'''
    assert clean(code, "area") == "import math\n\ndef area(r):\n    return math.pi * r ** 2"


def test_keeps_helpers_and_constants():
    code = "LIMIT = 3\ndef helper(x):\n    return x\ndef f(x):\n    return helper(x) + LIMIT\n"
    cleaned = clean(code, "f")
    assert "LIMIT = 3" in cleaned
    assert "def helper(x):" in cleaned


def test_docstring_only_body_becomes_pass():
    assert clean('def f():\n    """Only a docstring."""\n', "f") == "def f():\n    pass"


def test_nested_docstrings_removed():
    code = 'def f():\n    def g():\n        """inner"""\n        return 1\n    return g()\n'
    assert '"""' not in clean(code, "f")


def test_output_is_stable():
    code = "def f(a,b):\n  x=(a,b)\n  return x\n"
    once = clean(code, "f")
    assert clean(once, "f") == once


@pytest.mark.parametrize("code, message", [
    (None, "No code found"),
    ("", "No code found"),
    ("def f(:\n    pass", "Syntax error"),
    ("def g():\n    return 1\n", "'f' not found"),
    ("f = lambda: 1\n", "'f' not found"),
])
def test_unusable_code(code, message):
    with pytest.raises(CleanError, match=message):
        clean(code, "f")


def test_count_lines_ignores_blank_lines():
    assert count_lines("import math\n\ndef f():\n\n    return 1\n") == 3


@pytest.mark.parametrize("lines, valid", [(4, False), (5, True), (15, True), (16, False)])
def test_valid_length_bounds(lines, valid):
    code = "def f():\n" + "    x = 1\n" * (lines - 2) + "    return x"
    assert count_lines(code) == lines
    assert is_valid_length(code) is valid


# --- top-level assignments are kept only if the definitions need them ----------

@pytest.mark.parametrize("extra", [
    "result = f(2)",
    "y = input()",
    "result: int = f(2)",
    "a, b = (f(1), f(2))",
    "example = [1, 2]\noutput = f(example)",
    "x = 5",  # has the same name as f's parameter, but f doesn't read it
])
def test_drops_example_code(extra):
    assert clean(f"def f(x):\n    return x\n{extra}", "f") == "def f(x):\n    return x"


def test_drops_example_named_like_a_local_variable():
    code = "def f(x):\n    result = x\n    return result"
    assert clean(f"{code}\nresult = f(2)", "f") == code


@pytest.mark.parametrize("code", [
    "LIMIT = 3\n\ndef f(x):\n    return x + LIMIT",
    "BASE = 3\nLIMIT = BASE * 2\n\ndef f(x):\n    return x + LIMIT",
    "LIMIT: int = 3\n\ndef f(x):\n    return x + LIMIT",
    "LOW, HIGH = (1, 9)\n\ndef f(x):\n    return LOW <= x <= HIGH",
    "LIMIT = 3\n\ndef f(x=LIMIT):\n    return x",
    "wrap = staticmethod\n\n@wrap\ndef f(x):\n    return x",
    "Kind = int\n\ndef f(x: Kind):\n    return x",
    "Base = object\n\nclass A(Base):\n    pass\n\ndef f():\n    return A()",
    "LIMIT = 3\n\nclass A:\n    limit = LIMIT\n\ndef f():\n    return A.limit",
    "LIMIT = 3\n\ndef f(items):\n    return [i for i in items if i < LIMIT]",
    "LIMIT = 3\n\ndef f():\n\n    def g():\n        return LIMIT\n    return g()",
    "count = 0\n\ndef f():\n    global count\n    count += 1\n    return count",
    "cache = {}\ncache[0] = 1\n\ndef f(n):\n    return cache[n]",
    "square = lambda v: v * v\n\ndef f(x):\n    return square(x)",
    "def memo(g):\n    return g\n\ndef f(x):\n    return x\nf = memo(f)",
])
def test_keeps_what_the_definitions_need(code):
    assert clean(code, "f").replace("\n\n", "\n") == code.replace("\n\n", "\n")


def test_error_only_found_after_parsing():
    with pytest.raises(CleanError, match="Syntax error"):
        clean("def f(x):\n    nonlocal y\n    return x", "f")
