"""API v1 router aggregation. Mount modules here as phases add them."""

from fastapi import APIRouter

from .demo.router import router as demo_router
from .farm.router import router as farm_router
from .system.router import router as system_router

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(system_router)
api_router.include_router(demo_router)
api_router.include_router(farm_router)
