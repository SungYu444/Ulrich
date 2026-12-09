"""Aggregates the /api routers."""

from fastapi import APIRouter

from app.api import repositories

router = APIRouter()
router.include_router(repositories.router)
router.include_router(repositories.jobs_router)
