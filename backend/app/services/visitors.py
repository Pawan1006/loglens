"""Visitors: anonymous sessions. Plain functions, no web code, so tests can call them directly.

How it works: the browser keeps a random secret in a cookie. We store only the SHA-256 hash of
the secret. When a request arrives with a cookie, we hash it and look the hash up. A stolen
copy of the database therefore cannot be used to act as a visitor.
"""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Visitor

# The name of the session cookie.
COOKIE_NAME = "loglens_session"

# A real secret is 43 characters long. Anything much longer is garbage: do not even hash it.
MAX_TOKEN_CHARS = 128

# last_seen_at is refreshed at most this often.
LAST_SEEN_REFRESH = timedelta(hours=1)


def new_token() -> str:
    """A new random secret (256 bits), safe to put in a URL or a cookie."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """The SHA-256 of a secret, as 64 hex characters. This is what the database keeps."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_visitor(session: Session) -> tuple[Visitor, str]:
    """Add a new visitor. Returns (the visitor, the secret to give to the browser).

    This only flushes, it does not commit: the caller commits together with whatever the
    visitor is creating (their first upload), so a failure leaves no orphan visitor behind.
    """
    token = new_token()
    visitor = Visitor(token_hash=hash_token(token))
    session.add(visitor)
    session.flush()  # gives the visitor its id
    return visitor, token


def find_visitor(session: Session, token: str) -> Visitor | None:
    """The visitor that owns this secret, or None if the secret is unknown or malformed."""
    if not token or len(token) > MAX_TOKEN_CHARS:
        return None

    visitor = session.scalar(select(Visitor).where(Visitor.token_hash == hash_token(token)))
    if visitor is None:
        return None

    now = datetime.now(UTC)
    last_seen = visitor.last_seen_at
    if last_seen.tzinfo is None:
        last_seen = last_seen.replace(tzinfo=UTC)
    if now - last_seen > LAST_SEEN_REFRESH:
        visitor.last_seen_at = now
        session.commit()
    return visitor
