import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import pytest
from google import genai
from google.genai import _interactions_errors, types

import gemini_response
from gemini_response import _get_client, get_gemini_response


def connection_error():
    return _interactions_errors.APIConnectionError(request=None)


def timeout_error():
    return _interactions_errors.APITimeoutError(request=None)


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

    def fake_client(api_key, **options):
        created.append(api_key)
        return object()

    monkeypatch.setenv("API_KEY", "secret-key")
    monkeypatch.setattr(gemini_response.genai, "Client", fake_client)

    first = _get_client()
    second = _get_client()

    assert first is second
    assert created == ["secret-key"]


def test_client_has_a_60_second_timeout(monkeypatch):
    created = []
    monkeypatch.setenv("API_KEY", "secret-key")
    monkeypatch.setattr(gemini_response.genai, "Client", lambda **options: created.append(options) or object())

    _get_client()

    assert created[0]["http_options"].timeout == 60_000  # the SDK takes milliseconds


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

def test_connection_error_is_retried(use_client, sleeps):
    client = use_client(connection_error(), connection_error(), "finally")
    assert get_gemini_response("p") == "finally"
    assert len(client.calls) == 3
    assert sleeps == [1, 2]  # exponential backoff


def test_timeout_is_retried(use_client, sleeps):
    client = use_client(timeout_error(), "ok")
    assert get_gemini_response("p") == "ok"
    assert len(client.calls) == 2
    assert sleeps == [1]


def test_connection_error_gives_up_after_retries(use_client, sleeps):
    last = timeout_error()
    client = use_client(connection_error(), connection_error(), last)
    with pytest.raises(_interactions_errors.APIConnectionError) as excinfo:
        get_gemini_response("p")
    assert excinfo.value is last  # the last error is the one raised
    assert len(client.calls) == 3
    assert sleeps == [1, 2]  # no sleep after the last attempt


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
    client = use_client(connection_error(), "", "done")
    assert get_gemini_response("p") == "done"
    assert len(client.calls) == 3
    assert sleeps == [1, 2]


def test_custom_retry_count(use_client, sleeps):
    client = use_client(*[connection_error() for _ in range(5)])
    with pytest.raises(_interactions_errors.APIConnectionError):
        get_gemini_response("p", retries=5)
    assert len(client.calls) == 5
    assert sleeps == [1, 2, 4, 8]


def test_single_attempt_does_not_sleep(use_client, sleeps):
    use_client(connection_error())
    with pytest.raises(_interactions_errors.APIConnectionError):
        get_gemini_response("p", retries=1)
    assert sleeps == []


def test_unrelated_value_error_is_not_retried(use_client, sleeps):
    client = use_client(ValueError("bad argument"), "never reached")
    with pytest.raises(ValueError, match="bad argument"):
        get_gemini_response("p")
    assert len(client.calls) == 1
    assert sleeps == []


def test_unexpected_errors_are_not_retried(use_client, sleeps):
    client = use_client(ConnectionError("network down"), "never reached")
    with pytest.raises(ConnectionError):
        get_gemini_response("p")
    assert len(client.calls) == 1
    assert sleeps == []


# --- with the real SDK, against a local server -------------------------------
# These catch what fakes can't: which exceptions the SDK really raises, and
# which failures it already retries by itself.

@pytest.fixture
def local_api(monkeypatch):
    """Serve the given HTTP statuses in order, repeating the last one."""
    for proxy in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(proxy, raising=False)
    statuses, requests = [], []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("content-length", 0)))
            requests.append(self.path)
            status = statuses[min(len(requests), len(statuses)) - 1]
            if status == "disconnect":
                return
            body = {"error": {"code": status, "message": "fake"}}
            if status == 200:
                body = {"id": "x", "status": "completed",
                        "steps": [{"type": "model_output", "content": [{"type": "text", "text": "hi"}]}]}
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("retry-after", "0.01")
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    client = genai.Client(api_key="fake", http_options=types.HttpOptions(
        base_url=f"http://127.0.0.1:{server.server_port}", timeout=5000))
    monkeypatch.setattr(gemini_response, "_client", client)

    def serve(*new_statuses):
        statuses.extend(new_statuses)
        return requests

    yield serve
    server.shutdown()
    server.server_close()


def test_sdk_dropped_connection_is_retried(local_api, sleeps):
    requests = local_api("disconnect", 200)
    assert get_gemini_response("p") == "hi"
    assert len(requests) == 2


def test_sdk_refused_connection_is_retried(monkeypatch, sleeps):
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        port = unused.getsockname()[1]
    client = genai.Client(api_key="fake", http_options=types.HttpOptions(base_url=f"http://127.0.0.1:{port}"))
    monkeypatch.setattr(gemini_response, "_client", client)
    with pytest.raises(_interactions_errors.APIConnectionError):
        get_gemini_response("p")
    assert sleeps == [1, 2]


def test_silent_server_times_out_and_is_retried(monkeypatch, sleeps):
    monkeypatch.setenv("API_KEY", "fake")
    monkeypatch.setattr(gemini_response, "REQUEST_TIMEOUT", 1)
    for proxy in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(proxy, raising=False)
    with socket.socket() as silent:
        silent.bind(("127.0.0.1", 0))
        silent.listen()  # connections open, but nothing ever replies
        monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", f"http://127.0.0.1:{silent.getsockname()[1]}")
        with pytest.raises(_interactions_errors.APITimeoutError):
            get_gemini_response("p")  # through _get_client, so its timeout is what's tested
    assert sleeps == [1, 2]


@pytest.mark.parametrize("status", [429, 503])
def test_sdk_retries_temporary_http_errors(local_api, sleeps, status):
    requests = local_api(status, 200)
    assert get_gemini_response("p") == "hi"
    assert len(requests) == 2


@pytest.mark.parametrize("status", [429, 503])
def test_http_retries_are_not_multiplied(local_api, sleeps, status):
    requests = local_api(status)
    with pytest.raises(_interactions_errors.APIStatusError):
        get_gemini_response("p")
    assert len(requests) == 5  # the SDK's own limit, not 5 x 3


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_permanent_http_errors_are_not_retried(local_api, sleeps, status):
    requests = local_api(status)
    with pytest.raises(_interactions_errors.APIStatusError):
        get_gemini_response("p")
    assert len(requests) == 1
    assert sleeps == []
