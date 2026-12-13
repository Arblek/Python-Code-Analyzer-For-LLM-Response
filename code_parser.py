from gemini_response import get_gemini_response
import re

# A whole fenced block: the opening fence (with an optional language tag) and the
# closing fence must each start a line. Matching blocks whole means the closing
# fence of a ```bash block is never mistaken for the opening of the next one.
CODE_BLOCK = re.compile(
    r"^[ \t]*```[ \t]*([\w+-]*)[ \t]*\r?\n(.*?)^[ \t]*```",
    re.DOTALL | re.MULTILINE,
)
PYTHON_TAGS = {"", "python", "py"}

def extract_python_code_from_response(prompt: str):
    response = get_gemini_response(prompt)

    # Only the first Python (or untagged) block is checked, in case the model offers several alternatives
    for match in CODE_BLOCK.finditer(response):
        if match.group(1).lower() in PYTHON_TAGS:
            return match.group(2)
    return None
