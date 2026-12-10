"""Top-level API v1 router aggregation."""

from fastapi import APIRouter

from backend.auth.routes import router as auth_router
from backend.api.routes_ai import router as ai_router
from backend.api.routes_analysis import router as analysis_router
from backend.api.routes_dev_intelligence import router as dev_intelligence_router
from backend.api.routes_health import router as health_router
from backend.api.routes_synthesis import router as synthesis_router
from backend.api.routes_workspace import router as workspace_router

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth_router)
api_router.include_router(health_router)
api_router.include_router(ai_router)
api_router.include_router(analysis_router)
api_router.include_router(synthesis_router)
api_router.include_router(workspace_router)
api_router.include_router(dev_intelligence_router)
