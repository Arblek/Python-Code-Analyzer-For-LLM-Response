import re
import textwrap

# A whole fenced block: the opening fence (with an optional language tag) and the
# closing fence must each start a line. Matching blocks whole means the closing
# fence of a ```bash block is never mistaken for the opening of the next one.
CODE_BLOCK = re.compile(
    r"^[ \t]*```[ \t]*([\w+-]*)[ \t]*\r?\n(.*?)^[ \t]*```",
    re.DOTALL | re.MULTILINE,
)
PYTHON_TAGS = {"", "python", "py"}

def extract_python_code(text: str) -> str | None:
    """Return the first Python (or untagged) code block in the text, or None."""
    # Only the first one is used, in case the model offers several alternatives
    for match in CODE_BLOCK.finditer(text):
        if match.group(1).lower() in PYTHON_TAGS:
            # A block inside a list item is indented as a whole. dedent needs "\n" line
            # endings, or blank "\r\n" lines stop it from finding the indentation.
            return textwrap.dedent(match.group(2).replace("\r\n", "\n"))
    return None
