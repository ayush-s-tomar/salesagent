"""One structured log line per agent run.

Render shows stdout in its log viewer, so a single JSON line per run is enough to
answer "how long do runs take, how often does the fallback fire, did anyone hit the
quota". It records the profile slug from the URL (a public name), never the email
text, API keys or exception messages.
"""
import json
import time
import uuid
from urllib.parse import urlparse


def _slug(url):
    try:
        path = urlparse(url or "").path
    except Exception:
        return ""
    return path.rstrip("/").split("/")[-1][:60]


class RunLog:
    def __init__(self, url):
        self.run_id = uuid.uuid4().hex[:8]
        self.profile = _slug(url)
        self.started = time.monotonic()
        self.outcome = "ok"
        self.error = None
        self.fallback_email = False
        self.limited_profile = False
        self.score = None
        self._logged = False

    def add(self, event):
        event = event or {}
        msg = str(event.get("msg") or "")
        if "fallback template" in msg:
            self.fallback_email = True
        if "limited public data" in msg:
            self.limited_profile = True
        if event.get("step") == "complete":
            self.score = (event.get("data") or {}).get("score")

    def summary(self):
        return {
            "event": "agent_run",
            "run_id": self.run_id,
            "profile": self.profile,
            "outcome": self.outcome,
            "error": self.error,
            "duration_s": round(time.monotonic() - self.started, 2),
            "fallback_email": self.fallback_email,
            "limited_profile": self.limited_profile,
            "score": self.score,
        }

    def finish(self):
        """Print the summary once. Logging must never break a request."""
        if self._logged:
            return
        self._logged = True
        try:
            print(json.dumps(self.summary(), default=str), flush=True)
        except Exception:
            pass