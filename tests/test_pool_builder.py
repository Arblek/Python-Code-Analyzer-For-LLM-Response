import json
import random

import pytest

import llm_prompts
import pool_builder
import pool_store
from mutator import mutations
from pool_builder import build_pool, find_bugs, first_failure, prepare, update_pool, verify
from pool_store import fingerprint, is_playable

GOOD = "def double(n):\n    result = 0\n    for _ in range(2):\n        result += n\n    return result"
TESTS = json.dumps([{"func": "double", "args": [2], "expected": 4},
                    {"func": "double", "args": [0], "expected": 0}])
TASK = {"func": "double", "signature": "double(n)", "description": "returns n times two"}


# --- verify / build_pool ------------------------------------------------------

def test_verify_accepts_working_code():
    assert verify(GOOD, json.loads(TESTS)) is None


def test_verify_rejects_failing_tests():
    assert "passed 1/2" in verify(GOOD.replace("range(2)", "range(3)"), json.loads(TESTS))


def test_verify_rejects_static_errors():
    code = "def double(n):\n    while True:\n        n += 1"
    assert "Infinite loop" in verify(code, json.loads(TESTS))


def test_build_rejects_unparsable_tests():
    reports = []
    assert build_pool(lambda *args: reports.append(args), lambda: [(TASK, GOOD, "not json at all {", None)]) == []
    assert "Could not parse the tests" in reports[0][1]


def test_build_pool_keeps_only_verified_tasks():
    def generator():
        yield TASK, GOOD, TESTS, None
        yield {**TASK, "func": "bad"}, GOOD.replace("range(2)", "range(3)"), TESTS, None
        yield {**TASK, "func": "api"}, None, None, "RuntimeError: no key"

    reports = []
    pool = build_pool(lambda func, problem: reports.append((func, problem)), generator)

    assert [task["func"] for task in pool] == ["double"]
    assert pool[0]["tests"] == json.loads(TESTS)
    assert pool[0]["code"] == GOOD
    assert reports[0] == ("double", None)
    assert reports[1][0] == "bad" and reports[1][1]
    assert reports[2] == ("api", "RuntimeError: no key")


# --- required tests ------------------------------------------------------------

STRIPS_PUNCTUATION = """def word_frequency(text):
    counts = {}
    for word in text.split():
        word = ''.join(c for c in word if c.isalnum()).lower()
        if word:
            counts[word] = counts.get(word, 0) + 1
    return counts"""

KEEPS_PUNCTUATION = """def word_frequency(text):
    counts = {}
    for word in text.split():
        word = word.lower()
        counts[word] = counts.get(word, 0) + 1
    return counts"""


@pytest.mark.parametrize("code, accepted", [(STRIPS_PUNCTUATION, False), (KEEPS_PUNCTUATION, True)])
def test_word_frequency_must_keep_punctuation(code, accepted):
    task = next(t for t in llm_prompts.load_tasks() if t["func"] == "word_frequency")
    # A typical LLM reply: none of its tests contain punctuation
    weak_tests = json.dumps([{"func": "word_frequency", "args": ["Hi hi"], "expected": {"hi": 2}}])

    pool = build_pool(generator=lambda: [(task, code, weak_tests, None)])

    assert bool(pool) is accepted
    if accepted:
        assert len(pool[0]["tests"]) > 1  # saved, so mutants are checked against them too


def test_required_tests_do_not_hide_unparsable_tests():
    task = {**TASK, "required_tests": json.loads(TESTS)}
    reports = []
    assert build_pool(lambda *args: reports.append(args), lambda: [(task, GOOD, "nope {", None)]) == []
    assert "Could not parse the tests" in reports[0][1]


# --- precomputing the broken variants ------------------------------------------

def cached(**changes):
    return {**TASK, "code": GOOD, "tests": json.loads(TESTS), **changes}


def test_first_failure():
    tests = json.loads(TESTS)
    assert first_failure(GOOD, tests) is None
    assert "Expected 4, but got 6" in first_failure(GOOD.replace("range(2)", "range(3)"), tests)


def test_every_bug_really_fails_a_test():
    bugs = find_bugs(GOOD, json.loads(TESTS))
    assert bugs
    for bug in bugs:
        assert first_failure(bug["code"], json.loads(TESTS))
        assert bug["code"] != GOOD and bug["lines"] and bug["change"] and bug["failure"]


def test_surviving_mutants_are_left_out():
    calls = []

    def check(code, tests):
        calls.append(code)
        return "failed" if len(calls) == 3 else None  # only the third mutant "fails"

    assert [bug["code"] for bug in find_bugs(GOOD, [], check)] == [calls[2]]


def test_every_mutation_is_tried_once():
    calls = []
    find_bugs(GOOD, [], lambda code, tests: calls.append(code))
    assert set(calls) == {m.code for m in mutations(GOOD, random.Random(1))}
    assert len(calls) == len(set(calls))


def test_rebuilding_gives_the_same_bugs():
    assert prepare(cached()) == prepare(cached())


def test_built_tasks_are_playable():
    [task] = build_pool(generator=lambda: [(TASK, GOOD, TESTS, None)])
    assert is_playable(task)


def test_task_without_any_bug_is_rejected():
    code = "def double(n):\n    return n"
    tests = json.dumps([{"func": "double", "args": [0], "expected": 0}])
    reports = []
    assert build_pool(lambda *args: reports.append(args), lambda: [(TASK, code, tests, None)]) == []
    assert "no mutation" in reports[0][1]


def test_prepare_makes_a_task_playable():
    task, problem = prepare(cached())
    assert problem is None and is_playable(task)
    assert task["bugs_for"] == fingerprint(task)


def test_prepare_removes_formatting_giveaways():
    messy = "# adds n twice\n" + GOOD.replace("result = 0", "result=0  # start")
    task, problem = prepare(cached(code=messy))
    assert problem is None and task["code"] == GOOD


@pytest.mark.parametrize("task", [
    cached(code=GOOD.replace("range(2)", "range(3)")),  # fails its tests
    cached(code="def double(:"),
    cached(code="def other():\n    pass"),
    cached(tests=[]),
    {"func": "double"},
    "not a task",
])
def test_prepare_leaves_an_unusable_task_unchanged(task):
    result, problem = prepare(task)
    assert problem and result == task and not is_playable(result)


def test_update_prepares_an_old_pool_without_the_llm(monkeypatch, tmp_path):
    monkeypatch.setattr(pool_store, "POOL_FILE", tmp_path / "pool.json")
    monkeypatch.setattr(pool_builder, "build_pool", lambda report: pytest.fail("must not call the LLM"))

    pool, kept = update_pool([cached()])

    assert kept == 0 and is_playable(pool[0])
    assert pool_store.load_pool() == pool


def test_update_recomputes_after_the_tests_are_edited(monkeypatch, tmp_path):
    monkeypatch.setattr(pool_store, "POOL_FILE", tmp_path / "pool.json")
    ready, _ = prepare(cached())
    edited = {**ready, "tests": ready["tests"][:1]}
    assert not is_playable(edited)

    [updated], _ = update_pool([edited])

    assert is_playable(updated) and updated["bugs_for"] != ready["bugs_for"]


def test_update_never_drops_a_task_it_cannot_use(monkeypatch, tmp_path):
    monkeypatch.setattr(pool_store, "POOL_FILE", tmp_path / "pool.json")
    unusable = [{"func": "half-edited"}, "junk", cached(code="def double(:")]
    assert update_pool(unusable) == (unusable, 0)


def test_update_does_not_rewrite_a_ready_pool(monkeypatch):
    ready, _ = prepare(cached())
    monkeypatch.setattr(pool_builder, "save_pool", lambda pool: pytest.fail("nothing changed"))
    assert update_pool([ready]) == ([ready], 0)
