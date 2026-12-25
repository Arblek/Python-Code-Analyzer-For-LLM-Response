"""Checks on the task_pool.json that gets committed and deployed.

Run these before committing a refreshed pool: the LLM can write wrong code or
wrong tests, and these catch the mistakes that have already happened once."""
import json

import pytest

from llm_prompts import load_tasks
from pool_builder import first_failure, verify
from pool_store import POOL_FILE, is_playable

PROMPTS = {task["func"]: task for task in load_tasks()}
POOL = {task["func"]: task for task in json.loads(POOL_FILE.read_text(encoding="utf-8"))}


def test_pool_has_every_task():
    assert POOL.keys() == PROMPTS.keys()


@pytest.mark.parametrize("func", PROMPTS)
def test_task_is_ready_to_deploy(func):
    task, prompt = POOL[func], PROMPTS[func]
    assert is_playable(task), "out of date: run python pool_builder.py"
    assert (task["signature"], task["description"]) == (prompt["signature"], prompt["description"])
    for required in prompt.get("required_tests", []):
        assert required in task["tests"]
    assert verify(task["code"], task["tests"]) is None


def test_binary_search_tests_have_one_right_answer():
    for test in POOL["binary_search"]["tests"]:
        items, target = test["args"]
        assert items.count(target) <= 1, f"any index of {target} is valid: {test}"


def test_binary_search_may_return_any_matching_index():
    last_match = (
        "def binary_search(items, target):\n"
        "    for i in range(len(items) - 1, -1, -1):\n"
        "        if items[i] == target:\n"
        "            return i\n"
        "    return -1"
    )
    assert first_failure(last_match, POOL["binary_search"]["tests"]) is None
    assert "any of its indexes is valid" in POOL["binary_search"]["description"]


@pytest.mark.parametrize("items, expected", [
    ([[1], [1]], [[1]]),
    ([{"a": 1}, {"a": 1}], [{"a": 1}]),
    ([3, [1], 3, [1]], [3, [1]]),
])
def test_remove_duplicates_handles_unhashable_items(items, expected):
    test = {"func": "remove_duplicates", "args": [items], "expected": expected}
    assert first_failure(POOL["remove_duplicates"]["code"], [test]) is None


def test_remove_duplicates_rejects_a_set_based_solution():
    set_based = (
        "def remove_duplicates(items):\n"
        "    seen = set()\n"
        "    result = []\n"
        "    for item in items:\n"
        "        if item not in seen:\n"
        "            seen.add(item)\n"
        "            result.append(item)\n"
        "    return result"
    )
    assert first_failure(set_based, POOL["remove_duplicates"]["tests"]) is not None
