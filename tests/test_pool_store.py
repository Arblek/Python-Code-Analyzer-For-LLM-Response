import pytest

import pool_store
from pool_store import fingerprint, is_playable, load_pool, playable_tasks, save_pool


def ready_task():
    task = {"func": "f", "signature": "f(x)", "description": "returns x", "code": "def f(x):\n    return x",
            "tests": [{"func": "f", "args": [1], "expected": 1}],
            "bugs": [{"code": "def f(x):\n    return 0", "lines": [2], "change": "c", "failure": "failed"}]}
    return {**task, "bugs_for": fingerprint(task)}


def test_save_and_load_pool(tmp_path):
    path = tmp_path / "pool.json"
    pool = [ready_task()]
    save_pool(pool, path)
    assert load_pool(path) == pool


@pytest.mark.parametrize("content", [None, "not json", '{"a": 1}'])
def test_load_pool_without_usable_cache(tmp_path, content):
    path = tmp_path / "pool.json"
    if content is not None:
        path.write_text(content)
    assert load_pool(path) == []


def test_ready_task_is_playable():
    assert is_playable(ready_task())


@pytest.mark.parametrize("change", [
    {"code": "def f(x):\n    return x + 0"},
    {"tests": []},
    {"bugs": []},
    {"bugs": None},
    {"bugs": [{"code": "x"}]},
    {"bugs_for": None},
    {"signature": 5},
])
def test_stale_or_damaged_task_is_not_playable(change):
    assert not is_playable({**ready_task(), **change})


def test_new_rounds_version_makes_every_task_stale(monkeypatch):
    task = ready_task()
    monkeypatch.setattr(pool_store, "ROUNDS_VERSION", pool_store.ROUNDS_VERSION + 1)
    assert not is_playable(task)


def test_playable_tasks_skips_junk():
    task = ready_task()
    assert playable_tasks([{}, 1, None, "task", task]) == [task]


def test_failed_save_keeps_the_old_file(tmp_path, monkeypatch):
    path = tmp_path / "pool.json"
    old = [ready_task()]
    save_pool(old, path)

    def crash(source, target):
        raise OSError("disk problem")
    monkeypatch.setattr(pool_store.os, "replace", crash)

    with pytest.raises(OSError):
        save_pool(["new"], path)
    assert load_pool(path) == old
    assert list(tmp_path.iterdir()) == [path]  # no temporary file left behind


@pytest.mark.parametrize("content", ["[]", "[{}]", "[1, 2]", '[{"func": "f"}]', '[null, "task"]'])
def test_pool_without_a_single_task_is_not_a_pool(tmp_path, content):
    path = tmp_path / "pool.json"
    path.write_text(content)
    assert load_pool(path) == []


def test_badly_encoded_pool(tmp_path):
    path = tmp_path / "pool.json"
    path.write_bytes(b"\xff\xfe")
    assert load_pool(path) == []


def test_pool_with_some_bad_tasks_still_loads(tmp_path):
    path = tmp_path / "pool.json"
    pool = [ready_task(), {"func": "half-edited"}]
    save_pool(pool, path)
    assert load_pool(path) == pool


@pytest.mark.parametrize("field, value", [
    ("code", 5), ("lines", None), ("lines", []), ("lines", ["2"]), ("lines", 2), ("change", None), ("failure", []),
])
def test_damaged_bug_is_not_playable(field, value):
    task = ready_task()
    task["bugs"][0][field] = value
    assert not is_playable(task)
