from __future__ import annotations

import json
import re
from collections.abc import Iterator

from beartype import beartype

FENCED = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL | re.IGNORECASE)
# Swapping every angle bracket (not stripping tags) means no tag of any spelling, nesting or
# attribute form can be rebuilt inside a prompt wrapper.
NEUTRAL_BRACKETS = str.maketrans({"<": "‹", ">": "›"})


@beartype
def neutral_brackets(text: str) -> str:
    return text.translate(NEUTRAL_BRACKETS)


@beartype
def json_values(raw: str) -> Iterator[object]:
    """Decoded JSON candidates of a model reply, best first: the whole (unfenced) text, then the
    outermost {...} when the object is wrapped in prose."""
    text = raw.strip()
    fenced = FENCED.match(text)
    if fenced:
        text = fenced.group(1)
    candidates = [text]
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start : end + 1])
    for candidate in candidates:
        try:
            # strict=False tolerates literal newlines inside strings, a common model slip.
            yield json.loads(candidate, strict=False)
        except ValueError:
            continue
