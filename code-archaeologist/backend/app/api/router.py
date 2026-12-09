"""Aggregates the /api routers."""

from fastapi import APIRouter

from app.api import documents, github, repositories, symbols

router = APIRouter()
router.include_router(repositories.router)
router.include_router(repositories.jobs_router)
router.include_router(symbols.router)
router.include_router(github.router)
router.include_router(documents.router)
