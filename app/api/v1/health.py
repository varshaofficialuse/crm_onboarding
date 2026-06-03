from datetime import datetime, timezone
from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import get_settings
from app.core.database import get_async_session
from app.schemas.health import HealthResponse, MetricsResponse
from app.services.metrics_service import MetricsService

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def health(session: AsyncSession = Depends(get_async_session)):
    db_status = "connected"
    try:
        await session.execute(text("SELECT 1"))
    except Exception:
        db_status = "unavailable"

    redis_status = "unavailable"
    try:
        from app.core.redis import _pool
        import redis.asyncio as redis_lib
        client = redis_lib.Redis(connection_pool=_pool)
        await client.ping()
        redis_status = "connected"
        await client.aclose()
    except Exception:
        redis_status = "unavailable"

    celery_status = "unavailable"
    s = get_settings()
    if s.environment in ("local", "test"):
        # Don't probe Celery in non-prod — inspector blocks for timeout duration
        celery_status = "configured"
    else:
        try:
            from app.workers.celery_app import celery_app
            inspector = celery_app.control.inspect(timeout=1.0)
            stats = inspector.stats()
            celery_status = "running" if stats else "no_workers"
        except Exception:
            celery_status = "unavailable"

    overall = (
        "healthy"
        if db_status == "connected"
        else "degraded"
    )

    return {
        "status": overall,
        "database": db_status,
        "redis": redis_status,
        "celery": celery_status,
        "timestamp": datetime.now(timezone.utc),
    }


@router.get("/metrics", response_model=MetricsResponse)
async def metrics(session: AsyncSession = Depends(get_async_session)):
    return await MetricsService().get_metrics(session)
