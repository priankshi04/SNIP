from fastapi import APIRouter, Depends

from app.core.dependencies import require_admin
from app.models.user import User
from app.services import health_service

router = APIRouter(prefix="/admin/system-health", tags=["System health"])


@router.get("")
def system_health(admin: User = Depends(require_admin)):
    """FR-OPS1. If RabbitMQ cannot be asked the page still loads and says so (a redirect never depends on it)."""
    try:
        return health_service.snapshot()
    except health_service.HealthUnavailable as exc:
        return {"available": False, "error": str(exc)[:300], "totals": None, "queues": [], "warnings": [],
                "depth_series": [], "depth_queue": health_service.CHART_QUEUE}
