from google import genai
from google.genai import errors
import os
import time
from dotenv import load_dotenv

load_dotenv()

_client = None

def _get_client():
    # Create the client once and reuse it for every request
    global _client
    if _client is None:
        api_key = os.getenv("API_KEY")
        if not api_key:
            raise RuntimeError("API_KEY is not set. Add it to your .env file.")
        _client = genai.Client(api_key=api_key)
    return _client

def get_gemini_response(prompt: str, model="gemini-3.5-flash-lite", retries=3):
    for attempt in range(retries):
        try:
            interaction = _get_client().interactions.create(
                model=model,
                input=prompt
            )
            text = getattr(interaction, "output_text", None)
            if not text:
                raise ValueError("The model returned an empty response")
            return text
        except errors.ClientError as e:
            # 4xx errors (bad key, bad model name...) won't fix themselves; only retry rate limits
            if e.code != 429 or attempt == retries - 1:
                raise
        except (errors.ServerError, ValueError):
            if attempt == retries - 1:
                raise
        time.sleep(2 ** attempt)  # back off 1s, 2s, ...
