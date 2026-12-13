from types import SimpleNamespace

import pytest
from google.genai import errors

import gemini_response
from gemini_response import _get_client, get_gemini_response


def client_error(code):
    return errors.ClientError(code, {"error": {"code": code, "message": "client error"}})


def server_error(code=503):
    return errors.ServerError(code, {"error": {"code": code, "message": "server error"}})


class FakeClient:
    """Stands in for genai.Client. Each call to interactions.create uses the next
    outcome: an exception is raised, anything else is returned as output_text."""

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.calls = []
        self.interactions = SimpleNamespace(create=self._create)

    def _create(self, model, input):
        self.calls.append({"model": model, "input": input})
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return SimpleNamespace(output_text=outcome)


@pytest.fixture(autouse=True)
def reset_client(monkeypatch):
    # Every test starts without a cached client
    monkeypatch.setattr(gemini_response, "_client", None)


@pytest.fixture
def sleeps(monkeypatch):
    """Record backoff delays instead of actually sleeping."""
    delays = []
    monkeypatch.setattr(gemini_response.time, "sleep", delays.append)
    return delays


@pytest.fixture
def use_client(monkeypatch):
    def install(*outcomes):
        client = FakeClient(*outcomes)
        monkeypatch.setattr(gemini_response, "_client", client)
        return client
    return install


# --- _get_client -------------------------------------------------------------

def test_missing_api_key_raises(monkeypatch):
    monkeypatch.delenv("API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="API_KEY is not set"):
        _get_client()


def test_empty_api_key_raises(monkeypatch):
    monkeypatch.setenv("API_KEY", "")
    with pytest.raises(RuntimeError, match="API_KEY is not set"):
        _get_client()


def test_client_created_with_api_key_and_cached(monkeypatch):
    created = []

    def fake_client(api_key):
        created.append(api_key)
        return object()

    monkeypatch.setenv("API_KEY", "secret-key")
    monkeypatch.setattr(gemini_response.genai, "Client", fake_client)

    first = _get_client()
    second = _get_client()

    assert first is second
    assert created == ["secret-key"]


def test_missing_api_key_is_not_retried(monkeypatch, sleeps):
    monkeypatch.delenv("API_KEY", raising=False)
    with pytest.raises(RuntimeError):
        get_gemini_response("p")
    assert sleeps == []


# --- get_gemini_response: success --------------------------------------------

def test_returns_output_text(use_client, sleeps):
    client = use_client("hello")
    assert get_gemini_response("my prompt") == "hello"
    assert client.calls == [{"model": "gemini-3.5-flash-lite", "input": "my prompt"}]
    assert sleeps == []


def test_custom_model(use_client):
    client = use_client("hi")
    get_gemini_response("p", model="other-model")
    assert client.calls[0]["model"] == "other-model"


# --- get_gemini_response: retries --------------------------------------------

def test_rate_limit_is_retried(use_client, sleeps):
    client = use_client(client_error(429), client_error(429), "finally")
    assert get_gemini_response("p") == "finally"
    assert len(client.calls) == 3
    assert sleeps == [1, 2]  # exponential backoff


def test_rate_limit_gives_up_after_retries(use_client, sleeps):
    client = use_client(client_error(429), client_error(429), client_error(429))
    with pytest.raises(errors.ClientError) as excinfo:
        get_gemini_response("p")
    assert excinfo.value.code == 429
    assert len(client.calls) == 3
    assert sleeps == [1, 2]  # no sleep after the last attempt


@pytest.mark.parametrize("code", [400, 401, 403, 404])
def test_other_client_errors_are_not_retried(use_client, sleeps, code):
    client = use_client(client_error(code), "never reached")
    with pytest.raises(errors.ClientError) as excinfo:
        get_gemini_response("p")
    assert excinfo.value.code == code
    assert len(client.calls) == 1
    assert sleeps == []


def test_server_error_is_retried(use_client, sleeps):
    client = use_client(server_error(503), "ok")
    assert get_gemini_response("p") == "ok"
    assert len(client.calls) == 2
    assert sleeps == [1]


def test_server_error_gives_up_after_retries(use_client, sleeps):
    client = use_client(server_error(500), server_error(502), server_error(503))
    with pytest.raises(errors.ServerError) as excinfo:
        get_gemini_response("p")
    assert excinfo.value.code == 503  # the last error is the one raised
    assert len(client.calls) == 3


@pytest.mark.parametrize("empty", ["", None])
def test_empty_response_is_retried(use_client, sleeps, empty):
    client = use_client(empty, "text")
    assert get_gemini_response("p") == "text"
    assert len(client.calls) == 2


def test_empty_response_gives_up_after_retries(use_client, sleeps):
    use_client("", "", "")
    with pytest.raises(ValueError, match="empty response"):
        get_gemini_response("p")


def test_missing_output_text_attribute_counts_as_empty(use_client, sleeps):
    client = use_client()
    client.interactions.create = lambda model, input: SimpleNamespace()
    with pytest.raises(ValueError, match="empty response"):
        get_gemini_response("p", retries=1)


def test_mixed_failures_then_success(use_client, sleeps):
    client = use_client(server_error(), client_error(429), "done")
    assert get_gemini_response("p") == "done"
    assert len(client.calls) == 3
    assert sleeps == [1, 2]


def test_custom_retry_count(use_client, sleeps):
    client = use_client(*[server_error()] * 5)
    with pytest.raises(errors.ServerError):
        get_gemini_response("p", retries=5)
    assert len(client.calls) == 5
    assert sleeps == [1, 2, 4, 8]


def test_single_attempt_does_not_sleep(use_client, sleeps):
    use_client(server_error())
    with pytest.raises(errors.ServerError):
        get_gemini_response("p", retries=1)
    assert sleeps == []


def test_unexpected_errors_are_not_retried(use_client, sleeps):
    client = use_client(ConnectionError("network down"), "never reached")
    with pytest.raises(ConnectionError):
        get_gemini_response("p")
    assert len(client.calls) == 1
    assert sleeps == []
