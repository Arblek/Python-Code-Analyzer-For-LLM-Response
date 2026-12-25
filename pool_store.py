"""Load and save the task pool.

This is all a front end needs to get the tasks: it imports no LLM client and
no code runner, and never executes the code it loads."""
import hashlib
import json
import os
from pathlib import Path

POOL_FILE = Path(__file__).resolve().parent / "task_pool.json"
TASK_KEYS = {"func", "signature", "description", "code", "tests"}
BUG_KEYS = {"code", "lines", "change", "failure"}

# Bump this when the mutator or the runner changes what counts as a broken variant,
# so that every pool gets its variants recomputed.
ROUNDS_VERSION = 3


def is_task(task) -> bool:
    return (isinstance(task, dict) and TASK_KEYS <= task.keys()
            and all(isinstance(task[key], str) for key in ("func", "signature", "description", "code"))
            and isinstance(task["tests"], list))


def fingerprint(task) -> str:
    """Identifies what a task's broken variants were computed from."""
    source = json.dumps([ROUNDS_VERSION, task["code"], task["tests"]], sort_keys=True)
    return hashlib.sha256(source.encode()).hexdigest()


def is_bug(bug) -> bool:
    return (isinstance(bug, dict) and BUG_KEYS <= bug.keys()
            and all(isinstance(bug[key], str) for key in ("code", "change", "failure"))
            and isinstance(bug["lines"], list) and len(bug["lines"]) > 0
            and all(type(line) is int for line in bug["lines"]))


def is_playable(task) -> bool:
    """True if the task has broken variants, and they match its current code and tests."""
    if not is_task(task):
        return False
    bugs = task.get("bugs")
    return (isinstance(bugs, list) and len(bugs) > 0
            and all(map(is_bug, bugs))
            and task.get("bugs_for") == fingerprint(task))


def playable_tasks(pool) -> list:
    return [task for task in pool if is_playable(task)]


def load_pool(path=None) -> list:
    """Return the cached pool, or [] if there is no usable cache."""
    try:
        pool = json.loads(Path(path or POOL_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):  # ValueError: bad JSON or bad encoding
        return []
    # A pool with a few bad tasks still loads, so a half-finished edit isn't lost
    return pool if isinstance(pool, list) and any(map(is_task, pool)) else []


def save_pool(pool, path=None):
    """Replace the pool in one step, so a reader never sees a half-written file."""
    path = Path(path or POOL_FILE)
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        temporary.write_text(json.dumps(pool, indent=2), encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
