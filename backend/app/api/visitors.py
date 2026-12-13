"""The visitor session at the HTTP level: reading and setting the session cookie."""

from typing import Annotated

from fastapi import Depends, Request, Response
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.config import Settings
from app.db.models import Visitor
from app.services.visitors import COOKIE_NAME, create_visitor, find_visitor


def current_visitor(request: Request, db: Annotated[Session, Depends(get_db)]) -> Visitor | None:
    """The visitor of this request, or None if the browser has no valid session cookie.

    This never creates a visitor: opening the page or polling must not write to the database.
    """
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    return find_visitor(db, token)


def start_session(db: Session, response: Response, settings: Settings) -> Visitor:
    """Create a visitor and tell the browser its secret in a cookie.

    The caller commits (together with the first upload).
    """
    visitor, token = create_visitor(db)
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=settings.session_days * 24 * 60 * 60,
        httponly=True,  # page scripts cannot read it
        samesite="lax",  # other sites cannot make the browser send it with a POST or DELETE
        secure=settings.cookie_secure,  # only over HTTPS when turned on
        path="/",
    )
    return visitor
