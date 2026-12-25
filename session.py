"""One player's game, for any front end.

    session = GameSession(load_pool(), hard=True)
    shown = session.next_round()                       # safe to send to the player
    reveal = session.answer(shown.number, True, 4)     # safe to send once answered

Keep the session itself on the server: it holds the answer to the current round."""
import random
import threading
from dataclasses import asdict, dataclass

from pool_store import playable_tasks
from rounds import build_round, score_answer


class GameError(ValueError):
    """The player sent something the game can't accept."""


@dataclass(frozen=True)
class PublicRound:
    """What the player may see before answering. Don't add anything that depends on the answer."""
    number: int
    signature: str
    description: str
    code: str
    line_count: int
    hard: bool

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class Reveal:
    """What the player may see after answering."""
    number: int
    verdict_correct: bool
    line_correct: bool | None
    points: int
    broken: bool
    correct_code: str
    bug_lines: tuple
    change: str
    failure: str
    score: int
    streak: int
    best_streak: int

    def to_dict(self) -> dict:
        return asdict(self)


class GameSession:
    def __init__(self, pool, hard=False, rng: random.Random | None = None):
        self._tasks = playable_tasks(pool)
        if not self._tasks:
            raise ValueError("The pool has no playable tasks")
        self.hard = hard
        self.score = self.streak = self.best_streak = self.played = 0
        # Unpredictable by default. Pass a seeded Random only for repeatable local games.
        self._rng = rng or random.SystemRandom()
        self._deck = []
        self._last_task = None
        self._round = None
        # Two requests at once must not deal two rounds or score one round twice
        self._lock = threading.Lock()

    def _deal(self):
        """Go through every task before repeating one, and never repeat back to back."""
        if not self._deck:
            self._deck = self._tasks[:]
            self._rng.shuffle(self._deck)
            if len(self._deck) > 1 and self._deck[-1] is self._last_task:
                self._deck[0], self._deck[-1] = self._deck[-1], self._deck[0]
        self._last_task = self._deck.pop()
        return self._last_task

    def next_round(self) -> PublicRound:
        """Deal a round. Until it is answered this returns the same round, so reloading can't skip it."""
        with self._lock:
            if self._round is None:
                self._round = build_round(self._deal(), self._rng)
            return PublicRound(
                number=self.played + 1,
                signature=self._round.task["signature"],
                description=self._round.task["description"],
                code=self._round.shown_code,
                line_count=len(self._round.shown_code.splitlines()),
                hard=self.hard,
            )

    def answer(self, number: int, says_broken: bool, line: int | None = None) -> Reveal:
        """Score the current round. `line` is only used in hard mode, for a "broken" answer.

        Raises GameError, leaving the game as it was, if the answer isn't valid."""
        with self._lock:
            round_ = self._round
            if round_ is None or type(number) is not int or number != self.played + 1:
                raise GameError("That round is not waiting for an answer")
            # type() rather than truthiness: the string "false" is truthy, and True is an int
            if type(says_broken) is not bool:
                raise GameError("The answer must be true or false")
            if self.hard and says_broken:
                last = len(round_.shown_code.splitlines())
                if type(line) is not int or not 1 <= line <= last:
                    raise GameError(f"Pick a line between 1 and {last}")

            result = score_answer(round_, says_broken, line, self.hard)
            self._round = None
            self.played += 1
            self.score += result.points
            self.streak = self.streak + 1 if result.verdict_correct else 0
            self.best_streak = max(self.best_streak, self.streak)
            return Reveal(
                number=number,
                verdict_correct=result.verdict_correct,
                line_correct=result.line_correct,
                points=result.points,
                broken=round_.broken,
                correct_code=round_.correct_code,
                bug_lines=round_.bug_lines,
                change=round_.change,
                failure=round_.failure,
                score=self.score,
                streak=self.streak,
                best_streak=self.best_streak,
            )
