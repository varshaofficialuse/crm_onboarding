from fastapi import APIRouter
from app.api.v1.email_inbound import router as email_router
from app.api.v1.tickets import router as tickets_router
from app.api.v1.health import router as health_router

api_router = APIRouter()
api_router.include_router(email_router)
api_router.include_router(tickets_router)
api_router.include_router(health_router)
