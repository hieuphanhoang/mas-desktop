"""Who may act as the Owner: a proof given at start, then a session kept in memory only."""
from datetime import timedelta
import secrets

from .common import digest, stamp, token, utcnow

SESSION_DAYS = 7
MAX_START_TOKENS = 16


def matches(given, expected):
    return bool(given) and secrets.compare_digest(given.encode(), expected.encode())


class Owner:
    def __init__(self, secret=None):
        # Only MAS Desktop sends a secret. Otherwise nobody learns this one, so
        # a start token is the only way in.
        self.desktop = secret is not None
        self.secret = secret or token()
        self.sessions = {}
        self.start_tokens = []

    def start_token(self):
        """Open one session with it. Only its hash is kept, and only until then."""
        value = token()
        self.start_tokens = [*self.start_tokens, digest(value.encode())][-MAX_START_TOKENS:]
        return value

    def proves(self, secret, start_token):
        if matches(secret, self.secret):
            return True
        key = digest((start_token or "").encode())
        if key not in self.start_tokens:
            return False
        self.start_tokens.remove(key)
        return True

    def session(self, cookie):
        value = self.sessions.get(digest((cookie or "").encode()))
        return value if value and value["expires_at"] > stamp() else None

    def new_session(self):
        cookie, now = token(), stamp()
        self.sessions = {key: value for key, value in self.sessions.items() if value["expires_at"] > now}
        value = dict(csrf_token=token(), expires_at=stamp(utcnow() + timedelta(days=SESSION_DAYS)))
        self.sessions[digest(cookie.encode())] = value
        return cookie, value
