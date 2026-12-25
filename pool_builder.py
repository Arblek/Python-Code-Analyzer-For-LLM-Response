"""Build the task pool, ahead of play. This is the part that runs untrusted code.

    python pool_builder.py              find broken variants for new or edited tasks (no API calls)
    python pool_builder.py --refresh    regenerate the tasks with the LLM first

Don't import this from a web server: it executes LLM-written code.

A task only enters the pool if its code passes every static check and 100% of
its tests, so the game's "works" rounds really do work. Each task is saved with
every mutation that fails a test, so playing never has to run code."""
import argparse
import random

from code_cleaner import CleanError, clean
from grader import grade
from mutator import mutations
from pool_store import fingerprint, is_playable, is_task, load_pool, playable_tasks, save_pool
from runner import InvalidTestsError, parse_tests, run_harness
from safety_checker import VisitNodesSafety
from settings import TEST_TIMEOUT


def verify(code, tests, timeout=TEST_TIMEOUT):
    """Return None if the code is safe and passes every test, otherwise the reason it doesn't."""
    errors = VisitNodesSafety(code).errors
    if errors:
        return f"static check failed: {errors[0]}"
    report = grade(code, tests, timeout)
    if report.total == 0:
        return report.failures[0]
    if not report.all_passed:
        return f"passed {report.passed}/{report.total} tests (first failure: {report.failures[0]})"
    return None


def first_failure(code, tests, timeout=TEST_TIMEOUT):
    """Return the first failing test's message, or None if every test passes."""
    results = run_harness(code, tests, timeout, fail_fast=True)
    return next((message for message, score in results if score != 1), None)


def find_bugs(code, tests, check=first_failure) -> list:
    """Return every mutation that fails a test.

    A mutation that changes the code but not its behaviour would be unfair to
    call "broken", so it is left out."""
    bugs, seen = [], set()
    for mutation in mutations(code, random.Random(0)):  # seeded, so rebuilds give the same file
        if mutation.code in seen:
            continue
        seen.add(mutation.code)
        failure = check(mutation.code, tests)
        if failure:
            bugs.append({"code": mutation.code, "lines": list(mutation.lines),
                         "change": mutation.description, "failure": failure})
    return bugs


def add_bugs(task):
    """Return (task with its broken variants, None), or (task unchanged, problem).

    The task's code must already have passed verify."""
    bugs = find_bugs(task["code"], task["tests"])
    if not bugs:
        return task, "no mutation fails a test, so it could only ever be a 'works' round"
    prepared = {**task, "bugs": bugs}
    prepared["bugs_for"] = fingerprint(prepared)
    return prepared, None


def prepare(task):
    """Verify a cached task and find its broken variants, without calling the LLM."""
    if not is_task(task):
        return task, "malformed task"
    try:
        # The code may have been edited by hand or built by another Python version.
        # It must be formatted like its variants, or the formatting gives the answer away.
        code = clean(task["code"], task["func"])
    except CleanError as e:
        return task, str(e)
    problem = verify(code, task["tests"])
    if problem:
        return task, problem
    return add_bugs({**task, "code": code})


def build_pool(report=lambda func, problem: None, generator=None):
    """Generate and verify every task. `report(func, problem)` is called once per
    task, with problem=None when the task was accepted."""
    if generator is None:
        # Imported here: only generating needs the Gemini client and the API key
        from llm_prompts import code_and_tests, generate_game_code

        def generator():
            return code_and_tests(generate_game_code)

    pool = []
    for task, code, reply, problem in generator():
        func = task["func"]
        if not problem:
            try:
                # The LLM's tests, plus any hand-written ones from prompt.json
                tests = parse_tests(reply) + task.get("required_tests", [])
            except InvalidTestsError as e:
                problem = str(e)
            else:
                problem = verify(code, tests)
        if not problem:
            built, problem = add_bugs({
                "func": func,
                "signature": task["signature"],
                "description": task["description"],
                "code": code,
                "tests": tests,
            })
        report(func, problem)
        if not problem:
            pool.append(built)
    return pool


def merge_refresh(cached, built, failed):
    """Return the pool to save after a rebuild.

    A task that failed keeps its cached version, and a rebuild where nothing
    succeeded keeps the cache as it was."""
    if not built:
        return cached
    return built + [task for task in cached if is_task(task) and task["func"] in failed]


def update_pool(cached, refresh=False, report=lambda func, problem: None):
    """Bring the pool up to date and save it. Return (pool, number of tasks kept after failing).

    The LLM is only called for a refresh, or when there is no pool at all."""
    pool, kept = cached, 0
    if refresh or not cached:
        failed = set()

        def track(func, problem):
            if problem:
                failed.add(func)
            report(func, problem)

        built = build_pool(track)
        pool = merge_refresh(cached, built, failed)
        kept = len(pool) - len(built)

    updated = []
    for task in pool:
        if not is_playable(task):
            task, problem = prepare(task)
            name = task.get("func") if isinstance(task, dict) else None
            report(str(name or "(unnamed task)"), problem)
        updated.append(task)

    if updated != cached:
        save_pool(updated)
    return updated, kept


def main():
    parser = argparse.ArgumentParser(description="Build the pool of tasks and their broken variants.")
    parser.add_argument("--refresh", action="store_true", help="regenerate the tasks with the LLM")
    args = parser.parse_args()

    def report(func, problem):
        print(f"FAILED  {func}: {problem}" if problem else f"ok      {func}", flush=True)

    pool, kept = update_pool(load_pool(), args.refresh, report)
    if kept:
        print(f"Kept the previous version of {kept} task(s) that couldn't be refreshed.")
    ready = playable_tasks(pool)
    print(f"{len(ready)}/{len(pool)} tasks playable, {sum(len(task['bugs']) for task in ready)} broken variants")
    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
