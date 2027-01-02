"""GitHub OAuth: authorize URL, code exchange, and encrypted token storage.

The access token is never returned by the API. Sync prefers this token over ``GITHUB_TOKEN``.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.models import GithubOauthConnection, GithubOauthState
from app.errors import AppError

STATE_TTL = timedelta(minutes=10)
CONNECTION_ID = 1

# Tests replace this with an httpx.MockTransport.
transport: httpx.BaseTransport | None = None


def oauth_configured(settings: Settings | None = None) -> bool:
    s = settings or get_settings()
    return bool(s.github_client_id and s.github_client_secret and s.github_client_secret.get_secret_value())


def _fernet(settings: Settings) -> Fernet:
    secret = settings.github_oauth_secret or settings.github_client_secret
    if secret is None or not secret.get_secret_value():
        raise AppError("GitHub OAuth is not configured", code="github_oauth_not_configured")
    key = base64.urlsafe_b64encode(hashlib.sha256(secret.get_secret_value().encode()).digest())
    return Fernet(key)


def _require_https_or_local(url: str, label: str) -> None:
    parts = urlsplit(url)
    if parts.scheme != "https" and parts.hostname not in ("localhost", "127.0.0.1"):
        raise AppError(f"{label} must use https", code="invalid_github_oauth_url")


def start_oauth(db: Session) -> str:
    settings = get_settings()
    if not oauth_configured(settings):
        raise AppError("Set GITHUB_CLIENT_ID and GITHUB_CLIENT_SECRET to connect GitHub",
                       code="github_oauth_not_configured")
    _require_https_or_local(settings.github_oauth_base_url, "GITHUB_OAUTH_BASE_URL")
    state = secrets.token_urlsafe(32)
    db.add(GithubOauthState(state=state, expires_at=datetime.now(UTC) + STATE_TTL))
    db.commit()
    query = urlencode({
        "client_id": settings.github_client_id,
        "redirect_uri": settings.github_oauth_redirect_url,
        "scope": settings.github_oauth_scopes,
        "state": state,
    })
    return f"{settings.github_oauth_base_url.rstrip('/')}/login/oauth/authorize?{query}"


def _consume_state(db: Session, state: str) -> None:
    row = db.get(GithubOauthState, state)
    if row is None or row.expires_at < datetime.now(UTC):
        if row is not None:
            db.delete(row)
            db.commit()
        raise AppError("GitHub OAuth state is missing or expired", code="github_oauth_state")
    db.delete(row)
    db.commit()


def finish_oauth(db: Session, code: str, state: str) -> str:
    settings = get_settings()
    if not oauth_configured(settings):
        raise AppError("GitHub OAuth is not configured", code="github_oauth_not_configured")
    _consume_state(db, state)
    token_url = f"{settings.github_oauth_base_url.rstrip('/')}/login/oauth/access_token"
    with httpx.Client(timeout=settings.github_timeout_seconds, follow_redirects=False, transport=transport) as http:
        token_resp = http.post(token_url, headers={"Accept": "application/json"}, data={
            "client_id": settings.github_client_id,
            "client_secret": settings.github_client_secret.get_secret_value() if settings.github_client_secret else "",
            "code": code,
            "redirect_uri": settings.github_oauth_redirect_url,
        })
        if token_resp.status_code != 200:
            raise AppError("GitHub OAuth token exchange failed", code="github_oauth_exchange")
        payload: dict[str, Any] = token_resp.json()
        access = payload.get("access_token")
        if not isinstance(access, str) or not access:
            raise AppError("GitHub OAuth did not return an access token", code="github_oauth_exchange")
        user_resp = http.get(f"{settings.github_api_url.rstrip('/')}/user", headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {access}",
            "User-Agent": "developer-knowledge-archaeologist",
        })
        if user_resp.status_code != 200:
            raise AppError("GitHub OAuth could not read the connected account", code="github_oauth_user")
        login = user_resp.json().get("login")
        if not isinstance(login, str) or not login:
            raise AppError("GitHub OAuth could not read the connected account", code="github_oauth_user")
    encrypted = _fernet(settings).encrypt(access.encode()).decode()
    row = db.get(GithubOauthConnection, CONNECTION_ID)
    if row is None:
        db.add(GithubOauthConnection(id=CONNECTION_ID, login=login, scope=payload.get("scope"),
                                     token_encrypted=encrypted))
    else:
        row.login = login
        row.scope = payload.get("scope")
        row.token_encrypted = encrypted
        row.updated_at = datetime.now(UTC)
    db.commit()
    return login


def connection_status(db: Session) -> dict[str, Any]:
    settings = get_settings()
    row = db.get(GithubOauthConnection, CONNECTION_ID)
    return {
        "oauth_configured": oauth_configured(settings),
        "connected": row is not None,
        "login": None if row is None else row.login,
        "scope": None if row is None else row.scope,
    }


def oauth_token(db: Session) -> str | None:
    row = db.get(GithubOauthConnection, CONNECTION_ID)
    if row is None:
        return None
    try:
        return _fernet(get_settings()).decrypt(row.token_encrypted.encode()).decode()
    except (InvalidToken, AppError):
        return None


def disconnect(db: Session) -> None:
    row = db.get(GithubOauthConnection, CONNECTION_ID)
    if row is not None:
        db.delete(row)
        db.commit()


def resolve_github_token(db: Session) -> str | None:
    token = oauth_token(db)
    if token:
        return token
    settings = get_settings()
    if settings.github_token and settings.github_token.get_secret_value():
        return settings.github_token.get_secret_value()
    return None
