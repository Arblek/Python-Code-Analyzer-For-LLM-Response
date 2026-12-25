import sys

import pytest

import game
import pool_builder
import pool_store


def playable(task):
    task = {**task, "bugs": [{"code": "bug", "lines": [1], "change": "c", "failure": "failed"}]}
    return {**task, "bugs_for": pool_store.fingerprint(task)}


def cached_task(func, version="old"):
    return {"func": func, "signature": f"{func}(x)", "description": version, "code": version, "tests": []}


@pytest.fixture
def pool_file(tmp_path, monkeypatch):
    path = tmp_path / "pool.json"
    monkeypatch.setattr(pool_store, "POOL_FILE", path)
    return path


def fake_build(monkeypatch, succeeded, failed=()):
    def build(report):
        for func in succeeded:
            report(func, None)
        for func in failed:
            report(func, "API error")
        return [cached_task(func, "new") for func in succeeded]
    monkeypatch.setattr(pool_builder, "build_pool", build)


def versions(pool):
    return {task["func"]: task["code"] for task in pool}


def test_partial_refresh_keeps_tasks_that_failed(pool_file, monkeypatch):
    pool_store.save_pool([cached_task(f) for f in "abc"], pool_file)
    fake_build(monkeypatch, succeeded="a", failed="bc")

    pool = game.get_pool(refresh=True)

    assert versions(pool) == {"a": "new", "b": "old", "c": "old"}
    assert pool_store.load_pool(pool_file) == pool


def test_failed_refresh_keeps_the_whole_pool(pool_file, monkeypatch):
    old = [cached_task(f) for f in "abc"]
    pool_store.save_pool(old, pool_file)
    fake_build(monkeypatch, succeeded="", failed="abc")

    assert game.get_pool(refresh=True) == old
    assert pool_store.load_pool(pool_file) == old


def test_refresh_drops_tasks_removed_from_prompt_file(pool_file, monkeypatch):
    pool_store.save_pool([cached_task(f) for f in "ab"], pool_file)
    fake_build(monkeypatch, succeeded="a")
    assert versions(game.get_pool(refresh=True)) == {"a": "new"}


@pytest.mark.parametrize("content", [b"not json", b"\xff\xfe", b"[{}]", b"[1, 2]"])
def test_refresh_recovers_from_a_damaged_pool(pool_file, monkeypatch, content):
    pool_file.write_bytes(content)
    fake_build(monkeypatch, succeeded="a", failed="b")
    assert versions(game.get_pool(refresh=True)) == {"a": "new"}


def test_cached_pool_is_used_without_refresh(pool_file, monkeypatch):
    old = [playable(cached_task("a"))]
    pool_store.save_pool(old, pool_file)
    monkeypatch.setattr(pool_builder, "update_pool", lambda *args: pytest.fail("the pool was ready"))
    assert game.get_pool(refresh=False) == old


def test_unprepared_pool_is_prepared_without_the_llm(pool_file, monkeypatch):
    old = {"func": "inc", "signature": "inc(x)", "description": "returns x plus one",
           "code": "def inc(x):\n    return x + 1", "tests": [{"func": "inc", "args": [1], "expected": 2}]}
    pool_store.save_pool([old], pool_file)
    monkeypatch.setattr(pool_builder, "build_pool", lambda report: pytest.fail("must not call the LLM"))

    [task] = game.get_pool(refresh=False)

    assert pool_store.is_playable(task)
    assert pool_store.load_pool(pool_file) == [task]


# --- quitting ------------------------------------------------------------------

@pytest.mark.parametrize("error", [KeyboardInterrupt, EOFError])
@pytest.mark.parametrize("stage", ["get_pool", "difficulty", "play"])
def test_quitting_at_any_stage_has_no_traceback(monkeypatch, capsys, stage, error):
    def quit_game(*args, **kwargs):
        raise error

    task = playable(cached_task("a"))
    monkeypatch.setattr(sys, "argv", ["game.py"])
    monkeypatch.setattr(game, "get_pool", quit_game if stage == "get_pool" else lambda refresh: [task])
    monkeypatch.setattr(game.Prompt, "ask", quit_game if stage == "difficulty" else lambda *a, **k: "easy")
    monkeypatch.setattr(game, "play", quit_game if stage == "play" else lambda session: None)

    game.main()

    assert "Bye!" in capsys.readouterr().out
