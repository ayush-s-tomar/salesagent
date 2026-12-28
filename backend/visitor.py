"""Anonymous visitor ids: which browser owns which leads.

The browser makes a random id, keeps it in localStorage and sends it in the
X-Visitor-Id header. It is a bearer token, not a login: anyone who has the id can see
that visitor's leads, and clearing the browser's site data loses access to them. A
request with no header uses the shared anonymous space (owner ""), which is where API
clients, scripts and the eval runner live. A malformed id is rejected, not silently
treated as anonymous.
"""
import re
from typing import Optional

from fastapi import Header, HTTPException

_ID = re.compile(r"[A-Za-z0-9_-]{16,64}")


def owner_from_header(value: Optional[str]) -> str:
    if value is None or not value.strip():
        return ""
    candidate = value.strip()
    if not _ID.fullmatch(candidate):
        raise HTTPException(400, "Invalid visitor id")
    return candidate


def get_owner(x_visitor_id: Optional[str] = Header(default=None)) -> str:
    """FastAPI dependency: the owner for this request ("" for the anonymous space)."""
    return owner_from_header(x_visitor_id)