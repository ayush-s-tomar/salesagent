"""Sender settings from the browser: who signs the email and what is offered.

Both values go into an LLM prompt and into the saved draft, so they are cleaned first: one
line, no control or invisible characters, no angle or square brackets (a bracketed name would
trip the placeholder check), and a length cap. The visitor is writing their own prompt, so
this protects the prompt's structure, not other visitors. Empty values are dropped, which
makes the server fall back to its environment defaults.
"""
import re

MAX_NAME = 60
MAX_PRODUCT = 200

_CONTROL = re.compile("[\x00-\x1f\x7f]")
_INVISIBLE = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")
_BRACKETS = re.compile(r"[<>\[\]{}]")


def _clean(value, limit):
    if not isinstance(value, str):
        return ""
    text = _CONTROL.sub(" ", value)
    text = _INVISIBLE.sub("", text)
    text = _BRACKETS.sub("", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit].strip()


def clean_sender(name, product) -> dict:
    """Return {"name": ..., "product": ...} with only the non-empty cleaned values."""
    cleaned = {"name": _clean(name, MAX_NAME), "product": _clean(product, MAX_PRODUCT)}
    return {key: value for key, value in cleaned.items() if value}