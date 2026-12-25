"""Game logic: pick a precomputed round and score the player's answer.

Nothing here runs code. The broken variants are found ahead of time by
pool_builder.py, so a broken round is as quick to deal as a working one."""
import random
from dataclasses import dataclass

BROKEN_CHANCE = 0.5

VERDICT_POINTS = 1
LINE_POINTS = 2


@dataclass(frozen=True)
class Round:
    """A round including its answer. Never send it to the player: see session.PublicRound."""
    task: dict
    shown_code: str          # what the player sees
    correct_code: str        # the verified original
    broken: bool
    bug_lines: tuple = ()    # lines of shown_code that were changed
    change: str = ""         # e.g. "`<` changed to `<=`"
    failure: str = ""        # the first test the broken code fails


@dataclass(frozen=True)
class Result:
    verdict_correct: bool
    line_correct: bool | None   # None when no line was asked or the code works
    points: int


def build_round(task, rng: random.Random, broken_chance=BROKEN_CHANCE) -> Round:
    """Flip a coin between the task's code and one of its broken variants."""
    original = task["code"]
    bug = rng.choice(task["bugs"])
    # Build both rounds and then pick one: any work done for only one kind of
    # round would show in the response time and give the answer away.
    works = Round(task, original, original, False, (), "", "")
    broken = Round(task, bug["code"], original, True,
                   tuple(bug["lines"]), bug["change"], bug["failure"])
    return (works, broken)[rng.random() < broken_chance]


def score_answer(round_: Round, says_broken: bool, line: int | None = None, hard=False) -> Result:
    verdict_correct = says_broken == round_.broken
    points = VERDICT_POINTS if verdict_correct else 0

    line_correct = None
    if hard and round_.broken and says_broken:
        line_correct = line in round_.bug_lines
        if line_correct:
            points += LINE_POINTS
    return Result(verdict_correct, line_correct, points)
