"""Aggregates the /api routers."""

from fastapi import APIRouter

from app.api import documents, github, github_oauth, investigations, repositories, search, symbols, system

router = APIRouter()
router.include_router(system.router)
router.include_router(repositories.router)
router.include_router(repositories.jobs_router)
router.include_router(symbols.router)
router.include_router(github.router)
router.include_router(github_oauth.router)
router.include_router(documents.router)
router.include_router(search.router)
router.include_router(investigations.router)
