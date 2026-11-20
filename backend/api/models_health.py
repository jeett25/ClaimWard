from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.ai_adapters.model_registry import ModelRegistry
from backend.api.deps import get_current_user
from backend.database.session import get_db
from backend.services import detector_classes, settings_service

router = APIRouter(prefix="/system", tags=["System & AI Readiness"])


@router.get("/client-config")
def client_config(
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Runtime configuration the UI needs before offering evidence capture.

    Both values are admin-editable settings rather than build-time flags, so
    they can be changed without redeploying the frontend.
    """
    return {
        "dev_upload_enabled": settings_service.get_bool(
            db, settings_service.DEV_UPLOAD_ENABLED, default=False
        ),
        "capture_window_seconds": settings_service.get_int(
            db, settings_service.CAPTURE_WINDOW_SECONDS, default=30
        ),
        "visual_evidence_enabled": settings_service.get_bool(
            db, settings_service.VISUAL_EVIDENCE_ENABLED, default=False
        ),
    }

@router.get("/detector-classes")
def detector_classes_list(
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Every ingredient the detector can recognise.

    Drives the restaurant's ingredient picker. A dish may only be mapped to
    these names: anything else cannot be seen in a photograph, so a complaint
    about it could never be verified.
    """
    return {
        "detector_model": detector_classes.DETECTOR_MODEL,
        "count": len(detector_classes.get_detector_classes()),
        "classes": detector_classes.as_options(),
    }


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
