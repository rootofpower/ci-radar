"""Reduce a job log to the part we analyse and store (docs/adr/0011).

The excerpt is the last 400 lines plus every `##[error]` line with the 5 lines before it.
The service, the labeling tool and the evaluation all use this one function.
"""

import re
from collections import deque
from collections.abc import Iterable

from pydantic import BaseModel

from ci_radar.redact import redact_text

TAIL_LINES = 400
CONTEXT_LINES = 5
MAX_ERROR_LINES = 200  # some linters print thousands
MAX_LINE_LENGTH = 1000
ERROR_MARKER = "##[error]"

_TIMESTAMP = re.compile(r"^\ufeff?\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d+Z ?")
_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)?|[@-Z\\-_])")
_CONTROL = re.compile(r"[\x00-\x08\x0a-\x1f\x7f-\x9f]")


class Line(BaseModel):
    number: int  # 1-based position in the log; 0 for an annotation
    text: str


def build_excerpt(log: Iterable[str], annotations: Iterable[str] = ()) -> list[Line]:
    """Read a log once, in constant memory, and return the redacted excerpt."""
    kept: dict[int, str] = {}
    tail: deque[tuple[int, str]] = deque(maxlen=TAIL_LINES)
    errors = 0
    in_private_key = False
    for number, raw in enumerate(log, 1):
        text = _TIMESTAMP.sub("", raw.rstrip("\r\n"))
        # A key spans many short lines, so line-by-line patterns cannot see it.
        if "-----BEGIN" in text and "PRIVATE KEY" in text:
            in_private_key = True
        hide, in_private_key = in_private_key, in_private_key and "-----END" not in text
        tail.append((number, "[REDACTED]" if hide else text))
        if ERROR_MARKER in text and errors < MAX_ERROR_LINES:
            errors += 1
            kept.update(list(tail)[-CONTEXT_LINES - 1 :])
    kept.update(tail)
    # One annotation can hold several lines.
    lines = [Line(number=0, text=clean(row)) for text in annotations for row in text.splitlines()]
    return lines + [Line(number=number, text=clean(kept[number])) for number in sorted(kept)]


def clean(text: str) -> str:
    """Make one untrusted line safe to store and to print in a terminal."""
    text = _CONTROL.sub("", _ANSI.sub("", text))
    # Redact before cutting: half a token would no longer match its pattern.
    return redact_text(text)[:MAX_LINE_LENGTH]
