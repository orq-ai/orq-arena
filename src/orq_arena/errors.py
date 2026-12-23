"""Mistakes the user can fix, as opposed to bugs.

The CLI prints a ``UserError`` as one ``Error:`` line. Anything else still
tracebacks, on purpose: a bug should look like one.
"""

from __future__ import annotations

import json
from pathlib import Path


class UserError(Exception):
    """The message says what to fix, and where."""


class MissingKeyError(UserError, RuntimeError):
    """A live call needs ``ORQ_API_KEY`` and it is not set."""


def read_text(path: str | Path) -> str:
    try:
        return Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        raise UserError(f"{path} not found") from None
    except OSError as exc:
        raise UserError(f"cannot read {path}: {exc.strerror}") from None
    except UnicodeDecodeError:
        raise UserError(f"{path} is not a UTF-8 text file") from None


def parse_object(text: str, where: str) -> dict:
    """The JSON object in ``text``; ``where`` names the file, or ``file:line``."""
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise UserError(f"{where}: not valid JSON, {exc}") from None
    if not isinstance(data, dict):
        raise UserError(f"{where}: expected a JSON object, got {type(data).__name__}")
    return data
