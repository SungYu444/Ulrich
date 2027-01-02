"""GitHub OAuth endpoints. The callback is a browser redirect and does not return the token."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.session import get_db
from app.errors import AppError
from app.github import oauth

router = APIRouter(prefix="/github/oauth", tags=["github"])


@router.get("/status")
def oauth_status(db: Session = Depends(get_db)) -> dict[str, Any]:
    return oauth.connection_status(db)


@router.post("/start")
def oauth_start(db: Session = Depends(get_db)) -> dict[str, str]:
    return {"authorize_url": oauth.start_oauth(db)}


@router.get("/callback")
def oauth_callback(code: str | None = Query(default=None), state: str | None = Query(default=None),
                   error: str | None = Query(default=None), db: Session = Depends(get_db)) -> RedirectResponse:
    frontend = get_settings().github_oauth_frontend_url
    if error or not code or not state:
        return RedirectResponse(f"{frontend}?{urlencode({'github': 'error'})}", status_code=302)
    try:
        oauth.finish_oauth(db, code, state)
    except AppError:
        return RedirectResponse(f"{frontend}?{urlencode({'github': 'error'})}", status_code=302)
    return RedirectResponse(f"{frontend}?{urlencode({'github': 'connected'})}", status_code=302)


@router.post("/disconnect")
def oauth_disconnect(db: Session = Depends(get_db)) -> dict[str, bool]:
    oauth.disconnect(db)
    return {"connected": False}
