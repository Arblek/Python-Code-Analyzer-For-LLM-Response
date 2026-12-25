import random

import pytest

import rounds
from rounds import Round, build_round, score_answer

TASK = {
    "func": "count_positive",
    "signature": "count_positive(nums)",
    "description": "returns how many numbers in nums are greater than zero",
    "code": "def count_positive(nums):\n    return sum((n > 0 for n in nums))",
    "tests": [],
    "bugs": [
        {"code": f"def count_positive(nums):\n    return sum((n {op} 0 for n in nums))",
         "lines": [2], "change": op, "failure": f"failed {op}"}
        for op in (">=", "<", "!=")
    ],
}


def test_works_round_shows_original():
    round_ = build_round(TASK, random.Random(0), broken_chance=0)
    assert not round_.broken
    assert round_.shown_code == round_.correct_code == TASK["code"]
    assert round_.bug_lines == ()


def test_broken_round_shows_a_precomputed_bug():
    seen = set()
    for seed in range(50):
        round_ = build_round(TASK, random.Random(seed), broken_chance=1)
        bug = next(bug for bug in TASK["bugs"] if bug["code"] == round_.shown_code)
        assert round_.broken and round_.correct_code == TASK["code"]
        assert (round_.bug_lines, round_.change, round_.failure) == ((2,), bug["change"], bug["failure"])
        seen.add(round_.change)
    assert len(seen) == len(TASK["bugs"])


def test_both_kinds_of_round_do_the_same_work():
    """Response time must not give the answer away."""
    def calls_made(broken_chance):
        calls = []

        class CountingRandom(random.Random):
            def choice(self, items):
                calls.append("choice")
                return items[0]

            def random(self):
                calls.append("random")
                return 0.5

        build_round(TASK, CountingRandom(), broken_chance)
        return calls

    assert calls_made(0) == calls_made(1)


@pytest.mark.parametrize("broken_chance", [0, 1])
def test_both_rounds_are_built_whichever_is_shown(monkeypatch, broken_chance):
    built = []

    def recording_round(*args):
        round_ = Round(*args)
        built.append(round_.broken)
        return round_

    monkeypatch.setattr(rounds, "Round", recording_round)
    build_round(TASK, random.Random(0), broken_chance)
    assert built == [False, True]


def test_about_half_the_rounds_are_broken():
    rng = random.Random(0)
    assert 900 < sum(build_round(TASK, rng).broken for _ in range(2000)) < 1100


BROKEN = Round(TASK, "x", "y", True, bug_lines=(4,), change="c", failure="f")
WORKS = Round(TASK, "y", "y", False)


@pytest.mark.parametrize("round_, says_broken, line, hard, verdict, line_ok, points", [
    (BROKEN, True, None, False, True, None, 1),
    (BROKEN, False, None, False, False, None, 0),
    (WORKS, False, None, False, True, None, 1),
    (WORKS, True, None, False, False, None, 0),
    (BROKEN, True, 4, True, True, True, 3),
    (BROKEN, True, 2, True, True, False, 1),
    (BROKEN, False, None, True, False, None, 0),
    (WORKS, False, None, True, True, None, 1),
    (WORKS, True, 3, True, False, None, 0),
])
def test_score_answer(round_, says_broken, line, hard, verdict, line_ok, points):
    result = score_answer(round_, says_broken, line, hard)
    assert (result.verdict_correct, result.line_correct, result.points) == (verdict, line_ok, points)
