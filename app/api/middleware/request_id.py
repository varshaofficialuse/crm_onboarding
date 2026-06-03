import uuid
from starlette.middleware.base import BaseHTTPMiddleware
from app.core.logging import bind_trace, clear_trace


class RequestIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        trace_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
        request.state.trace_id = trace_id
        bind_trace(trace_id)
        response = await call_next(request)
        response.headers["X-Request-ID"] = trace_id
        clear_trace()
        return response
