from google import genai
from google.genai import types
import os
import time
from dotenv import load_dotenv
from settings import REQUEST_TIMEOUT

load_dotenv()

_client = None


class EmptyResponseError(ValueError):
    """The model replied without any text."""


def _is_connection_error(error: Exception) -> bool:
    # The Interactions API has its own exceptions (not google.genai.errors), and the
    # SDK doesn't export them, so match on the class name. Timeouts are a subclass.
    return any(cls.__name__ == "APIConnectionError" for cls in type(error).__mro__)

def _get_client():
    # Create the client once and reuse it for every request
    global _client
    if _client is None:
        api_key = os.getenv("API_KEY")
        if not api_key:
            raise RuntimeError("API_KEY is not set. Add it to your .env file.")
        _client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=REQUEST_TIMEOUT * 1000),  # in milliseconds
        )
    return _client

def get_gemini_response(prompt: str, model="gemini-3.5-flash-lite", retries=3):
    """Return the model's reply.

    The SDK already retries 408, 409, 429 and 5xx, honouring Retry-After, so those
    aren't retried again here. It does not retry dropped connections, timeouts or
    empty replies: `retries` is the number of attempts for those."""
    for attempt in range(retries):
        try:
            interaction = _get_client().interactions.create(
                model=model,
                input=prompt
            )
            text = getattr(interaction, "output_text", None)
            if not text:
                raise EmptyResponseError("The model returned an empty response")
            return text
        except Exception as e:
            retryable = isinstance(e, EmptyResponseError) or _is_connection_error(e)
            if not retryable or attempt == retries - 1:
                raise
        time.sleep(2 ** attempt)  # back off 1s, 2s, ...
