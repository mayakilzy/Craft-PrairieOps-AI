"""API v1 router aggregation. Mount modules here as phases add them."""

from fastapi import APIRouter

from .demo.router import router as demo_router
from .economics.router import decision_router as economics_decision_router
from .economics.router import router as economics_router
from .farm.exchange import router as farm_exchange_router
from .farm.resources import router as farm_resources_router
from .farm.router import router as farm_router
from .farm.tasks import router as farm_tasks_router
from .governance.auth_router import router as auth_router
from .governance.router import router as governance_router
from .planner.router import router as planner_router
from .signals.router import router as signals_router
from .system.router import router as system_router

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(system_router)
api_router.include_router(auth_router)
api_router.include_router(governance_router)
api_router.include_router(demo_router)
api_router.include_router(farm_router)
api_router.include_router(farm_resources_router)
api_router.include_router(farm_tasks_router)
api_router.include_router(farm_exchange_router)
api_router.include_router(signals_router)
api_router.include_router(planner_router)
api_router.include_router(economics_router)
api_router.include_router(economics_decision_router)
