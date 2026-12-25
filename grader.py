from dataclasses import dataclass

from runner import run_harness
from settings import TEST_TIMEOUT


@dataclass(frozen=True)
class GradeReport:
    total: int = 0
    passed: int = 0
    failures: tuple = ()  # one message for each failed test, or why none could run

    @property
    def score(self) -> float:
        return 100 * self.passed / self.total if self.total else 0.0

    @property
    def all_passed(self) -> bool:
        return self.total > 0 and self.passed == self.total


def grade(code: str, tests: list, timeout: float = TEST_TIMEOUT) -> GradeReport:
    if not tests:
        return GradeReport(failures=("No tests to run",))

    results = run_harness(code, tests, timeout)
    return GradeReport(
        total=len(tests),
        passed=sum(1 for _, score in results if score == 1),
        failures=tuple(message for message, score in results if score != 1),
    )
