import ast
import random

import pytest

from mutator import changed_lines, find_candidates, mutations

CODE = """def binary_search(items, target):
    lo, hi = (0, len(items) - 1)
    while lo <= hi:
        mid = (lo + hi) // 2
        if items[mid] == target and True:
            return mid
        elif not items[mid] > target:
            lo += 1
        else:
            hi = mid - 1
    return -1"""


def all_mutations(code, seed=0):
    return list(mutations(code, random.Random(seed)))


def single(code):
    """The one-line function body after each possible mutation, keyed by description."""
    return {m.description: m.code.splitlines()[1].strip() for m in all_mutations(code)}


@pytest.mark.parametrize("code, description, expected", [
    ("def f(a, b):\n    return a + b", "`+` changed to `-`", "return a - b"),
    ("def f(a, b):\n    return a * b", "`*` changed to `//`", "return a // b"),
    ("def f(a, b):\n    return a % b", "`%` changed to `//`", "return a // b"),
    ("def f(a, b):\n    return a < b", "`<` changed to `<=`", "return a <= b"),
    ("def f(a, b):\n    return a == b", "`==` changed to `!=`", "return a != b"),
    ("def f(a, b):\n    return a in b", "`in` changed to `not in`", "return a not in b"),
    ("def f(a, b):\n    return a and b", "`and` changed to `or`", "return a or b"),
    ("def f(a):\n    return not a", "`not` removed", "return a"),
    ("def f():\n    return True", "`True` changed to `False`", "return False"),
    ("def f():\n    return 2", "`2` changed to `3`", "return 3"),
    ("def f():\n    return 2", "`2` changed to `1`", "return 1"),
    ("def f():\n    return -1", "`-1` changed to `0`", "return 0"),
    ("def f():\n    return -1", "`-1` changed to `-2`", "return -2"),
    ("def f(a):\n    a += 1\n    return a", "`+=` changed to `-=`", "a -= 1"),
])
def test_each_mutation_kind(code, description, expected):
    assert single(code)[description] == expected


def test_negate_condition():
    code = "def f(a):\n    if a:\n        return 1\n    return 0"
    negated = [m for m in all_mutations(code) if m.description == "condition negated with `not`"]
    assert len(negated) == 1
    assert negated[0].code.splitlines()[1] == "    if not a:"
    assert negated[0].lines == (2,)


def test_true_is_not_treated_as_int():
    descriptions = single("def f():\n    return True")
    assert set(descriptions) == {"`True` changed to `False`"}


def test_reported_line_is_the_changed_line():
    original = CODE.splitlines()
    found = all_mutations(CODE)
    assert found
    for mutation in found:
        mutated = mutation.code.splitlines()
        assert len(mutated) == len(original), "mutations must only replace, never delete"
        differing = tuple(i for i, (a, b) in enumerate(zip(original, mutated), start=1) if a != b)
        assert mutation.lines == differing, mutation.description


def test_every_mutant_is_valid_python_and_different():
    for mutation in all_mutations(CODE):
        ast.parse(mutation.code)
        assert mutation.code != CODE


def test_line_numbers_match_unparsed_code_with_blank_lines():
    code = "import math\n\ndef f(x):\n    return math.floor(x) + 1"
    lines = {m.lines for m in all_mutations(code)}
    assert lines == {(4,)}


def test_same_seed_same_order():
    assert all_mutations(CODE, seed=7) == all_mutations(CODE, seed=7)
    assert all_mutations(CODE, seed=7) != all_mutations(CODE, seed=8)


def test_nothing_to_mutate():
    assert all_mutations("def f(x):\n    return x") == []


def test_candidates_cover_every_compare_operator():
    tree = ast.parse("def f(a, b, c):\n    return a < b <= c")
    compares = [c for c in find_candidates(tree) if c.kind == "compare"]
    assert [c.detail for c in compares] == [0, 1]


def test_changed_lines():
    assert changed_lines("a\nb\nc", "a\nB\nc") == (2,)
    assert changed_lines("a\nb", "a\nb") == ()


@pytest.mark.parametrize("original, mutated, line", [
    ("a\nb", "b\nb", 1),
    ("d\na\nb", "d\nb\nb", 2),
    ("d\na\na\nb\nb\nr", "d\na\nb\nb\nb\nr", 3),
])
def test_changed_lines_with_repeated_lines(original, mutated, line):
    assert changed_lines(original, mutated) == (line,)


def test_bug_line_when_the_mutant_equals_the_next_line():
    code = "def f(a):\n    a += 1\n    a += 2"
    mutation = next(m for m in all_mutations(code) if m.description == "`1` changed to `2`")
    assert mutation.lines == (2,)


# --- negating a condition must not look machine-made ---------------------------

@pytest.mark.parametrize("before, after", [("<", ">="), ("<=", ">"), (">", "<="), (">=", "<")])
@pytest.mark.parametrize("template", [
    "def f(a, b):\n    if a {} b:\n        return 1",
    "def f(a, b):\n    while a {} b:\n        a += b",
    "def f(a, b):\n    return a if a {} b else b",
])
def test_comparison_is_negated_by_inverting_it(template, before, after):
    found = {m.description: m.code for m in all_mutations(template.format(before))}
    assert found[f"`{before}` changed to `{after}`"] == template.format(after)


@pytest.mark.parametrize("condition", [
    "a < b", "a == b", "a != b", "a in b", "a not in b", "a is b", "a is not b", "a <= b <= c",
    "not a", "a and b", "a or not b", "True", "1", "a % 2", "(a := b)",
])
@pytest.mark.parametrize("keyword", ["if", "while"])
def test_no_giveaway_negations(keyword, condition):
    code = f"def f(a, b, c):\n    {keyword} {condition}:\n        return 1"
    for mutation in all_mutations(code):
        # Only a `not` that was already in the original may follow the keyword
        assert mutation.code.count(f"{keyword} not ") <= code.count(f"{keyword} not "), mutation.code
        assert "not not" not in mutation.code, mutation.code


@pytest.mark.parametrize("condition", ["a", "a.ready", "a[0]", "isinstance(a, list)"])
def test_truth_tests_are_still_negated(condition):
    found = [m.code for m in all_mutations(f"def f(a):\n    if {condition}:\n        return 1")]
    assert f"def f(a):\n    if not {condition}:\n        return 1" in found


@pytest.mark.parametrize("op", ["==", "!=", "in", "not in", "is", "is not"])
def test_inverting_does_not_duplicate_the_operator_swap(op):
    found = [m.code for m in all_mutations(f"def f(a, b):\n    if a {op} b:\n        return a")]
    assert len(found) == len(set(found)) == 1


# --- arithmetic nobody would write by hand -------------------------------------

@pytest.mark.parametrize("expression, giveaway", [
    ("x + 1", "x + 0"),
    ("1 + x", "0 + x"),
    ("x - 1", "x - 0"),
    ("x * 2", "x * 1"),
    ("2 * x", "1 * x"),
    ("x * 1 + 5", "x // 1 + 5"),
    ("x // 2", "x // 1"),
    ("x % 2", "x % 1"),
    ("x / 2", "x / 1"),
    ("x ** 2", "x ** 1"),
    ("x + 0", "x + -1"),
    ("x - 0", "x - -1"),
    ("x * x", "x // x"),
    ("x + x", "x - x"),
])
def test_giveaway_arithmetic_is_skipped(expression, giveaway):
    found = [m.code for m in all_mutations(f"def f(x):\n    return {expression}")]
    assert f"def f(x):\n    return {giveaway}" not in found


@pytest.mark.parametrize("statement, giveaway", [
    ("x += 1", "x += 0"), ("x -= 1", "x -= 0"), ("x *= 2", "x *= 1"), ("x //= 2", "x //= 1"),
    ("x[0] += 1", "x[0] += 0"),
])
def test_giveaway_assignment_is_skipped(statement, giveaway):
    found = [m.code for m in all_mutations(f"def f(x):\n    {statement}\n    return x")]
    assert f"def f(x):\n    {giveaway}\n    return x" not in found


@pytest.mark.parametrize("code, kept", [
    ("return x + 1", "return x + 2"),
    ("return x + 1", "return x - 1"),
    ("return x % 3", "return x % 2"),
    ("return x * y", "return x // y"),
    ("count = 1", "count = 0"),             # a wrong start value is a natural bug
    ("return items[1]", "return items[0]"),
    ("return x == 1", "return x == 0"),
    ("return x + 0 < y", "return x + 0 <= y"),  # the original already had the + 0
])
def test_natural_mutations_are_kept(code, kept):
    found = [m.code for m in all_mutations(f"def f(x, y, items):\n    {code}")]
    assert f"def f(x, y, items):\n    {kept}" in found
