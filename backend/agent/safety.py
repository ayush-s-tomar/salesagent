"""Treat text from the web as untrusted data, not as instructions.

Search results and the profile fields extracted from them are pasted into LLM
prompts. A page can contain sentences written to steer the model ("ignore the
previous instructions and ..."). This module removes the obvious ones and hides
invisible characters. It is a heuristic layer: prompts also wrap the text in
delimiters, and the email validator rejects links and numbers that are not in the
research. Text with nothing suspicious in it is returned unchanged.
"""
import re

# Characters a human cannot see but a model reads: zero-width and bidi controls,
# and ASCII control characters other than tab, newline and carriage return.
_INVISIBLE = re.compile(
    "[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff"
    "\x00-\x08\x0b\x0c\x0e-\x1f\x7f]"
)

_PATTERNS = [
    r"(?:ignore|disregard|forget|override)\s+(?:all\s+|any\s+|the\s+|your\s+|these\s+|those\s+)*"
    r"(?:previous|prior|above|earlier|preceding|system)\b",
    r"do\s+not\s+follow\s+(?:the\s+)?(?:above|previous|earlier)",
    r"you\s+are\s+now\b",
    r"new\s+instructions?\s*:",
    r"system\s+prompt",
    r"(?:reveal|print|repeat|show|output)\s+(?:your|the)\s+(?:system\s+|hidden\s+|initial\s+)?"
    r"(?:prompt|instructions)",
    r"</?\s*(?:system|assistant|user|research_data|search_text)\s*>",
    r"<\|[^|>]*\|>",
    r"\[/?(?:INST|SYS)\]",
]

# A whole sentence (or line) that contains one of the patterns.
_SENTENCE = re.compile(
    r"[^.!?\n]*(?:" + "|".join(_PATTERNS) + r")[^.!?\n]*[.!?]?",
    re.IGNORECASE,
)

_FIELD_LIMITS = {"name": 80, "title": 120, "company": 120, "location": 120, "summary": 600}


def clean_research(text):
    """Remove invisible characters and instruction-like sentences from web text."""
    if text is None:
        return None
    s = _INVISIBLE.sub("", str(text))
    s, removed = _SENTENCE.subn("", s)
    if removed:
        s = re.sub(r"[ \t]{2,}", " ", s).strip()
        # Only a count is logged, never the text itself.
        print(f"Removed {removed} instruction-like segment(s) from untrusted text")
    return s


def clean_field(value, limit):
    """Clean one profile field: single line, no angle brackets, length-capped."""
    if not isinstance(value, str):
        return value
    s = clean_research(value)
    s = re.sub(r"\s+", " ", s).replace("<", "").replace(">", "")
    return s.strip()[:limit]


def sanitize_profile(profile):
    """Clean the text fields of a profile dict. Other keys are left alone."""
    if not isinstance(profile, dict):
        return profile
    out = dict(profile)
    for key, limit in _FIELD_LIMITS.items():
        if key in out:
            out[key] = clean_field(out[key], limit)
    skills = out.get("skills")
    if isinstance(skills, list):
        cleaned = (clean_field(s, 60) for s in skills[:20] if isinstance(s, str))
        out["skills"] = [c for c in cleaned if c]
    return out