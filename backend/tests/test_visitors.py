"""Visitor sessions: an anonymous cookie that ties uploads to one browser."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Response
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.api.visitors import current_visitor, start_session
from app.core.config import Settings, get_settings
from app.db.models import Visitor
from app.services.visitors import COOKIE_NAME, create_visitor, find_visitor, hash_token


def make_client(db_session: Session, tmp_path: Path, secure: bool = False) -> TestClient:
    """A tiny app with two routes that use the session code, on a fresh database."""
    settings = Settings(data_dir=tmp_path, cookie_secure=secure)
    app = FastAPI()

    @app.get("/me")
    def me(visitor: Annotated[Visitor | None, Depends(current_visitor)]) -> dict:
        return {"id": None if visitor is None else visitor.id}

    @app.post("/start")
    def start(
        response: Response,
        db: Annotated[Session, Depends(get_db)],
        config: Annotated[Settings, Depends(get_settings)],
    ) -> dict:
        visitor = start_session(db, response, config)
        db.commit()
        return {"id": visitor.id}

    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app)


# --- The service ---


def test_a_new_visitor_stores_only_the_hash_of_its_secret(db_session: Session) -> None:
    visitor, token = create_visitor(db_session)
    db_session.commit()

    assert len(token) >= 40
    assert visitor.token_hash == hash_token(token)
    assert visitor.token_hash != token


def test_two_visitors_get_different_secrets(db_session: Session) -> None:
    _, first = create_visitor(db_session)
    _, second = create_visitor(db_session)
    assert first != second


def test_a_visitor_is_found_by_its_secret(db_session: Session) -> None:
    visitor, token = create_visitor(db_session)
    db_session.commit()

    found = find_visitor(db_session, token)

    assert found is not None
    assert found.id == visitor.id


def test_an_unknown_or_malformed_secret_finds_nobody(db_session: Session) -> None:
    create_visitor(db_session)
    db_session.commit()

    assert find_visitor(db_session, "not-a-real-secret") is None
    assert find_visitor(db_session, "") is None
    assert find_visitor(db_session, "x" * 1000) is None


def test_last_seen_is_refreshed_only_when_it_is_old(db_session: Session) -> None:
    visitor, token = create_visitor(db_session)
    recent = datetime.now(UTC) - timedelta(minutes=5)
    visitor.last_seen_at = recent
    db_session.commit()

    find_visitor(db_session, token)
    assert visitor.last_seen_at == recent  # recent enough: no write

    visitor.last_seen_at = datetime.now(UTC) - timedelta(hours=2)
    db_session.commit()

    find_visitor(db_session, token)
    assert visitor.last_seen_at > datetime.now(UTC) - timedelta(minutes=1)


# --- The cookie ---


def test_a_browser_without_a_cookie_is_nobody_and_gets_no_cookie(
    db_session: Session, tmp_path: Path
) -> None:
    client = make_client(db_session, tmp_path)

    response = client.get("/me")

    assert response.json() == {"id": None}
    assert "set-cookie" not in response.headers
    assert db_session.scalar(select(Visitor)) is None  # reading never creates a visitor


def test_starting_a_session_sets_a_safe_cookie(db_session: Session, tmp_path: Path) -> None:
    client = make_client(db_session, tmp_path)

    header = client.post("/start").headers["set-cookie"].lower()

    assert f"{COOKIE_NAME}=" in header
    assert "httponly" in header
    assert "samesite=lax" in header
    assert "path=/" in header
    assert "max-age=2592000" in header  # 30 days
    assert "secure" not in header  # off by default (plain http in development)


def test_the_secure_flag_follows_the_setting(db_session: Session, tmp_path: Path) -> None:
    client = make_client(db_session, tmp_path, secure=True)

    header = client.post("/start").headers["set-cookie"].lower()

    assert "secure" in header


def test_the_browser_is_recognised_on_the_next_request(db_session: Session, tmp_path: Path) -> None:
    client = make_client(db_session, tmp_path)

    started = client.post("/start").json()["id"]

    assert client.get("/me").json() == {"id": started}


def test_two_browsers_are_two_different_visitors(db_session: Session, tmp_path: Path) -> None:
    first = make_client(db_session, tmp_path)
    second = make_client(db_session, tmp_path)

    first_id = first.post("/start").json()["id"]
    second_id = second.post("/start").json()["id"]

    assert first_id != second_id
    assert first.get("/me").json() == {"id": first_id}
    assert second.get("/me").json() == {"id": second_id}


def test_a_forged_cookie_is_ignored(db_session: Session, tmp_path: Path) -> None:
    client = make_client(db_session, tmp_path)
    client.post("/start")
    client.cookies.set(COOKIE_NAME, "a-secret-somebody-made-up")

    assert client.get("/me").json() == {"id": None}


def test_the_database_never_holds_the_secret_from_the_cookie(
    db_session: Session, tmp_path: Path
) -> None:
    client = make_client(db_session, tmp_path)
    client.post("/start")
    secret = client.cookies.get(COOKIE_NAME)

    stored = db_session.scalar(select(Visitor.token_hash))

    assert secret is not None
    assert stored == hash_token(secret)
    assert stored != secret
