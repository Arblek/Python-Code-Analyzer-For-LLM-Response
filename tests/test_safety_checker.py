import textwrap

import pytest

from safety_checker import VisitNodesSafety


def check(code):
    return VisitNodesSafety(textwrap.dedent(code)).errors


# --- parsing -----------------------------------------------------------------

def test_clean_code_has_no_errors():
    assert check("""
        def add(a, b):
            return a + b
    """) == []


def test_syntax_error():
    checker = VisitNodesSafety("def f(:\n    pass\n")
    assert checker.errors == ["Syntax error at line 1"]
    assert checker.tree is None


def test_indentation_error():
    assert check("def f():\nreturn 1\n") == ["Indentation error at line 2"]


def test_no_code():
    checker = VisitNodesSafety(None)
    assert checker.errors == ["No code found"]
    assert checker.tree is None


def test_empty_string_is_valid():
    assert check("") == []


# --- infinite loops ----------------------------------------------------------

@pytest.mark.parametrize("condition", ["True", "1", "'yes'"])
def test_while_constant_true_without_exit(condition):
    assert check(f"""
        while {condition}:
            x = 1
    """) == ["Infinite loop at line 2"]


@pytest.mark.parametrize("condition", ["False", "0", "None", "''"])
def test_while_constant_false_is_fine(condition):
    assert check(f"""
        while {condition}:
            pass
    """) == []


@pytest.mark.parametrize("exit_statement", ["break", "return 1", "raise ValueError()"])
def test_while_true_with_exit(exit_statement):
    assert check(f"""
        def f():
            while True:
                if g():
                    {exit_statement}
    """) == []


def test_break_in_nested_loop_does_not_exit_outer():
    assert check("""
        while True:
            for i in range(3):
                break
    """) == ["Infinite loop at line 2"]


def test_return_in_nested_loop_exits_outer():
    assert check("""
        def f():
            while True:
                for i in range(3):
                    return i
    """) == []


def test_exit_inside_nested_function_does_not_count():
    assert check("""
        while True:
            def g():
                return 1
            h = lambda: 2
    """) == ["Infinite loop at line 2"]


def test_condition_variable_never_modified():
    assert check("""
        i = 0
        while i < 10:
            print(i)
    """) == ["Possible infinite loop at line 3: ['i'] never modified in loop"]


def test_multiple_unmodified_condition_variables_are_sorted():
    errors = check("""
        while b < a:
            pass
    """)
    assert errors == ["Possible infinite loop at line 2: ['a', 'b'] never modified in loop"]


@pytest.mark.parametrize("body", [
    "i += 1",
    "i = i + 1",
    "i: int = i + 1",
    "a, i = 1, i + 1",
    "for i in range(3): pass",
    "del i",
    "(i := i + 1)",
])
def test_condition_variable_modified(body):
    assert check(f"""
        i = 0
        while i < 10:
            {body}
    """) == []


def test_method_call_counts_as_modification():
    assert check("""
        while items:
            items.pop()
    """) == []


def test_attribute_condition_modified():
    assert check("""
        while self.count < 10:
            self.count += 1
    """) == []


def test_attribute_condition_modified_via_base_object():
    assert check("""
        while node.next:
            node = node.next
    """) == []


def test_attribute_condition_not_modified():
    errors = check("""
        while self.count < 10:
            other = 1
    """)
    assert errors == ["Possible infinite loop at line 2: ['self.count'] never modified in loop"]


def test_call_in_condition_is_not_judged():
    assert check("""
        while not q.empty():
            print(1)
    """) == []


def test_while_without_exit_but_with_break_skips_variable_check():
    assert check("""
        while i < 10:
            break
    """) == []


def test_nested_while_reported_separately():
    errors = check("""
        while True:
            while True:
                pass
    """)
    assert sorted(errors) == ["Infinite loop at line 2", "Infinite loop at line 3"]


# --- unreachable code --------------------------------------------------------

@pytest.mark.parametrize("terminator", ["return 1", "raise ValueError()"])
def test_code_after_terminator(terminator):
    assert check(f"""
        def f():
            {terminator}
            x = 2
    """) == ["Unreachable code at line 4"]


@pytest.mark.parametrize("terminator", ["break", "continue"])
def test_code_after_loop_terminator(terminator):
    assert check(f"""
        def f():
            for i in range(3):
                {terminator}
                print(i)
    """) == ["Unreachable code at line 5"]


def test_only_first_dead_statement_reported():
    assert check("""
        def f():
            return 1
            a = 1
            b = 2
    """) == ["Unreachable code at line 4"]


def test_unreachable_in_if_else_and_try_blocks():
    errors = check("""
        def f(x):
            if x:
                return 1
                a = 1
            else:
                return 2
                b = 2
            try:
                raise ValueError()
                c = 3
            except ValueError:
                return 3
                d = 4
            finally:
                return 4
                e = 5
    """)
    assert errors == [f"Unreachable code at line {n}" for n in (5, 8, 11, 14, 17)]


def test_unreachable_in_match_case():
    errors = check("""
        def f(x):
            match x:
                case 1:
                    return 1
                    y = 2
    """)
    assert errors == ["Unreachable code at line 6"]


def test_return_in_if_does_not_make_following_code_unreachable():
    assert check("""
        def f(x):
            if x:
                return 1
            return 2
    """) == []


def test_nested_function_unreachable_reported_once():
    errors = check("""
        def outer():
            def inner():
                return 1
                x = 2
            return inner
    """)
    assert errors == ["Unreachable code at line 5"]


def test_unreachable_in_async_function():
    assert check("""
        async def f():
            return 1
            await g()
    """) == ["Unreachable code at line 4"]


def test_unreachable_in_method():
    assert check("""
        class A:
            def m(self):
                return 1
                pass
    """) == ["Unreachable code at line 5"]


def test_module_level_code_not_checked_for_unreachable():
    # Only function bodies are inspected
    assert check("""
        for i in range(3):
            break
            print(i)
    """) == []


# --- mutable default arguments -----------------------------------------------

@pytest.mark.parametrize("default, kind", [
    ("[]", "list"),
    ("{}", "dictionary"),
    ("{1}", "set"),
])
def test_mutable_default(default, kind):
    assert check(f"""
        def f(x={default}):
            return x
    """) == [f"Mutable {kind} argument in function definition at line: 2"]


def test_mutable_keyword_only_default():
    assert check("""
        def f(*, x=[]):
            return x
    """) == ["Mutable list argument in function definition at line: 2"]


def test_keyword_only_without_default():
    assert check("""
        def f(*, x, y=None):
            return x
    """) == []


@pytest.mark.parametrize("default", ["None", "()", "0", "'s'", "frozenset()", "list()"])
def test_immutable_or_call_default_is_fine(default):
    assert check(f"""
        def f(x={default}):
            return x
    """) == []


def test_only_first_mutable_default_reported():
    assert check("""
        def f(a=[], b={}):
            return a, b
    """) == ["Mutable list argument in function definition at line: 2"]


def test_mutable_default_in_async_function():
    assert check("""
        async def f(x={}):
            return x
    """) == ["Mutable dictionary argument in function definition at line: 2"]


def test_mutable_default_reported_on_default_line():
    assert check("""
        def f(
            a,
            b=[],
        ):
            return a
    """) == ["Mutable list argument in function definition at line: 4"]


# --- combined ----------------------------------------------------------------

def test_multiple_issues_in_one_function():
    errors = check("""
        def f(x=[]):
            while True:
                pass
            return x
    """)
    assert set(errors) == {
        "Mutable list argument in function definition at line: 2",
        "Infinite loop at line 3",
    }


# --- valid loops that must not be reported -------------------------------------

@pytest.mark.parametrize("statement", ["yield 1", "x = yield", "yield from items"])
def test_generator_loop_is_not_infinite(statement):
    assert check(f"""
        def f(items):
            while True:
                {statement}
    """) == []


def test_yield_in_nested_function_does_not_count():
    assert check("""
        while True:
            def g():
                yield 1
    """) == ["Infinite loop at line 2"]


@pytest.mark.parametrize("loop", ["for x in items:", "while x < 3:"])
def test_break_in_a_nested_loops_else_exits_the_outer_loop(loop):
    assert check(f"""
        def f(items, x):
            while True:
                {loop}
                    x += 1
                else:
                    break
    """) == []


def test_break_deeper_inside_a_nested_loops_else():
    assert check("""
        def f(items, done):
            while True:
                for x in items:
                    pass
                else:
                    if done:
                        break
    """) == []


def test_break_in_a_loop_inside_a_loops_else_does_not_exit_the_outer_loop():
    assert check("""
        while True:
            for x in a:
                pass
            else:
                for y in b:
                    break
    """) == ["Infinite loop at line 2"]


@pytest.mark.parametrize("condition, call", [
    ("h", "heappop(h)"),
    ("h", "heapq.heappop(h)"),
    ("h", "process(items=h)"),
    ("not h", "fill(h)"),
    ("h and k", "consume(h)"),
    ("self.h", "heapq.heappop(self.h)"),
    ("self.h", "drain(self)"),
    ("h[0]", "consume(h)"),
])
def test_container_passed_to_a_function_may_be_modified(condition, call):
    assert check(f"""
        while {condition}:
            {call}
    """) == []


@pytest.mark.parametrize("condition, call", [
    ("h", "print(h)"),           # can't modify it
    ("h", "str(h)"),
    ("i < n", "out.append(i)"),  # a forgotten i += 1: passing a number can't change it
    ("i < n", "process(i)"),
    ("i != n", "process(i)"),
    ("h", "process(other)"),
    ("h", "process(h + extra)"),
])
def test_passing_an_argument_does_not_hide_an_infinite_loop(condition, call):
    errors = check(f"""
        while {condition}:
            {call}
    """)
    assert len(errors) == 1 and "Possible infinite loop" in errors[0]
