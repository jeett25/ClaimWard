from fastapi import APIRouter
from backend.ai_adapters.model_registry import ModelRegistry

router = APIRouter(prefix="/system", tags=["System & AI Readiness"])

@router.get("/health")
def health_check():
    return {
        "status": "HEALTHY",
        "service": "FoodGuard Backend API",
        "version": "1.0.0"
    }

@router.get("/ai-readiness")
def ai_readiness():
    registry = ModelRegistry.get_instance()
    health = registry.check_health()
    all_ready = all(h.get("status") == "READY" for h in health.values())
    return {
        "overall_status": "READY" if all_ready else "PARTIALLY_READY",
        "models": health
    }
