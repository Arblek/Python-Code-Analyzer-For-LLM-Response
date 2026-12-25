import json
import random
from concurrent.futures import ThreadPoolExecutor
from dataclasses import fields

import pytest

import session as session_module
from pool_store import fingerprint
from session import GameError, GameSession, PublicRound


def make_task(name="f"):
    task = {
        "func": name,
        "signature": f"{name}(x)",
        "description": "returns x plus one",
        "code": f"def {name}(x):\n    y = x + 1\n    return y",
        "tests": [{"func": name, "args": [1], "expected": 2, "note": "SECRET-TEST"}],
        "bugs": [{"code": f"def {name}(x):\n    y = x - 1\n    return y", "lines": [2],
                  "change": "SECRET-CHANGE", "failure": "SECRET-FAILURE"}],
    }
    return {**task, "bugs_for": fingerprint(task)}


@pytest.fixture
def start(monkeypatch):
    """Start a session in which every round is broken, or every round works."""
    build = session_module.build_round

    def start_session(broken=True, hard=False, pool=None):
        monkeypatch.setattr(session_module, "build_round",
                            lambda task, rng: build(task, rng, broken_chance=1 if broken else 0))
        return GameSession(pool or [make_task()], hard, random.Random(0))
    return start_session


# --- the public view -----------------------------------------------------------

def test_public_round_has_only_safe_fields():
    # If this fails, make sure the new field can't give the answer away
    assert {field.name for field in fields(PublicRound)} == {
        "number", "signature", "description", "code", "line_count", "hard"}


@pytest.mark.parametrize("broken", [True, False])
def test_public_round_contains_no_answer(start, broken):
    shown = start(broken).next_round()
    sent = json.dumps(shown.to_dict())
    assert "SECRET" not in sent
    other = make_task()["code"] if broken else make_task()["bugs"][0]["code"]
    assert other not in shown.to_dict().values()


def test_works_and_broken_rounds_look_alike(start):
    broken, works = start(True).next_round().to_dict(), start(False).next_round().to_dict()
    del broken["code"], works["code"]
    assert broken == works


def test_reveal_has_the_answer_and_is_json(start):
    game = start(True)
    reveal = game.answer(game.next_round().number, True)
    sent = json.loads(json.dumps(reveal.to_dict()))
    assert sent["broken"] is True and sent["bug_lines"] == [2]
    assert (sent["change"], sent["failure"]) == ("SECRET-CHANGE", "SECRET-FAILURE")
    assert "SECRET-TEST" not in json.dumps(sent)


# --- score and streak ----------------------------------------------------------

def test_score_and_streak(start):
    game = start(True)
    history = []
    for says_broken in (True, True, False, True):
        reveal = game.answer(game.next_round().number, says_broken)
        history.append((reveal.score, reveal.streak, reveal.best_streak))
    assert history == [(1, 1, 1), (2, 2, 2), (2, 0, 2), (3, 1, 2)]
    assert (game.played, game.score, game.best_streak) == (4, 3, 2)


@pytest.mark.parametrize("line, points, line_correct", [(2, 3, True), (3, 1, False)])
def test_hard_mode_line(start, line, points, line_correct):
    game = start(True, hard=True)
    reveal = game.answer(game.next_round().number, True, line)
    assert (reveal.points, reveal.line_correct) == (points, line_correct)


def test_easy_mode_ignores_the_line(start):
    game = start(True)
    assert game.answer(game.next_round().number, True, 2).points == 1


def test_hard_mode_needs_no_line_for_works(start):
    game = start(False, hard=True)
    assert game.answer(game.next_round().number, False).points == 1


def test_unanswered_round_is_not_counted(start):
    game = start()
    game.next_round()
    assert game.played == 0


# --- untrusted answers ---------------------------------------------------------

@pytest.mark.parametrize("says_broken", ["false", "true", 1, 0, None, []])
def test_verdict_must_be_a_bool(start, says_broken):
    game = start()
    number = game.next_round().number
    with pytest.raises(GameError):
        game.answer(number, says_broken)
    assert game.played == 0


@pytest.mark.parametrize("line", [None, 0, -1, 4, True, "2", 2.0, [2]])
def test_invalid_line_is_rejected_and_can_be_retried(start, line):
    game = start(True, hard=True)
    number = game.next_round().number
    with pytest.raises(GameError):
        game.answer(number, True, line)
    assert game.played == 0
    assert game.answer(number, True, 2).points == 3


@pytest.mark.parametrize("number", [0, 2, True, "1", None])
def test_wrong_round_number_is_rejected(start, number):
    game = start()
    game.next_round()
    with pytest.raises(GameError):
        game.answer(number, True)


def test_cannot_answer_before_a_round_is_dealt(start):
    with pytest.raises(GameError):
        start().answer(1, True)


def test_answer_cannot_be_replayed(start):
    game = start()
    number = game.next_round().number
    game.answer(number, True)
    with pytest.raises(GameError):
        game.answer(number, True)
    game.next_round()
    with pytest.raises(GameError):
        game.answer(number, True)
    assert game.score == 1


def test_reloading_cannot_skip_or_reroll():
    game = GameSession([make_task(name) for name in "abcde"])
    assert len({game.next_round() for _ in range(30)}) == 1


def test_simultaneous_answers_score_once(start):
    game = start()
    number = game.next_round().number

    def submit(_):
        try:
            return game.answer(number, True).points
        except GameError:
            return 0

    with ThreadPoolExecutor(16) as executor:
        assert sum(executor.map(submit, range(64))) == 1
    assert (game.played, game.score) == (1, 1)


# --- dealing -------------------------------------------------------------------

def play_names(game, count):
    names = []
    for _ in range(count):
        shown = game.next_round()
        names.append(shown.signature)
        game.answer(shown.number, False)
    return names


def test_every_task_before_a_repeat():
    names = play_names(GameSession([make_task(n) for n in "abcde"], rng=random.Random(0)), 50)
    for i in range(0, 50, 5):
        assert len(set(names[i:i + 5])) == 5


@pytest.mark.parametrize("size", [2, 3, 14])
def test_no_task_twice_in_a_row(size):
    names = play_names(GameSession([make_task(f"f{i}") for i in range(size)], rng=random.Random(0)), 2000)
    assert all(a != b for a, b in zip(names, names[1:]))


def test_single_task_can_repeat():
    assert play_names(GameSession([make_task()]), 3) == ["f(x)"] * 3


def test_same_seed_same_game():
    pool = [make_task(n) for n in "abcde"]
    games = [GameSession(pool, rng=random.Random(4)) for _ in range(2)]
    assert play_names(games[0], 12) == play_names(games[1], 12)


def test_sessions_are_unpredictable_by_default():
    assert isinstance(GameSession([make_task()])._rng, random.SystemRandom)


def test_unprepared_tasks_are_not_dealt():
    stale = {**make_task("stale"), "bugs_for": "old"}
    assert set(play_names(GameSession([stale, make_task()]), 4)) == {"f(x)"}


@pytest.mark.parametrize("pool", [[], [{}], [{**make_task(), "bugs": []}]])
def test_no_playable_tasks(pool):
    with pytest.raises(ValueError):
        GameSession(pool)
