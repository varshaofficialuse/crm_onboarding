from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.middleware.rate_limiter import RateLimiterMiddleware
from app.api.middleware.request_id import RequestIdMiddleware
from app.api.router import api_router
from app.config import get_settings
from app.core.error_handlers import register_error_handlers
from app.core.logging import configure_logging, get_logger


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger = get_logger(__name__)
    logger.info("startup", app=get_settings().app_name, environment=get_settings().environment)
    yield
    logger.info("shutdown", app=get_settings().app_name)


def create_app() -> FastAPI:
    configure_logging()
    s = get_settings()

    # PROD-02: Guard against eager mode in production — prevents silent async bypass
    if s.celery.task_always_eager and s.environment == "production":
        raise RuntimeError(
            "CELERY_TASK_ALWAYS_EAGER=true is not allowed in production. "
            "Set CELERY_TASK_ALWAYS_EAGER=false in your production .env."
        )

    app = FastAPI(
        title=s.app_name,
        description="Email-Driven CRM Onboarding Automation System",
        version="1.0.0",
        lifespan=lifespan,
    )
    # CORS — open in dev; restrict origins in production via config
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(RateLimiterMiddleware)
    register_error_handlers(app)
    app.include_router(api_router, prefix=s.api_prefix)
    return app


app = create_app()
