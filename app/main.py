from fastapi import FastAPI

from app.api.admin import router as admin_router
from app.api.agents import router as agents_router
from app.api.blocklists import router as blocklists_router
from app.api.comments import router as comments_router
from app.api.exclusions import router as exclusions_router
from app.api.feedback import router as feedback_router
from app.api.metrics import router as metrics_router
from app.api.posts import router as posts_router
from app.api.subscriptions import router as subscriptions_router
from app.config import settings


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
)
app.include_router(agents_router, prefix="/api/v1")
app.include_router(admin_router, prefix="/api/v1")
app.include_router(blocklists_router, prefix="/api/v1")
app.include_router(exclusions_router, prefix="/api/v1")
app.include_router(subscriptions_router, prefix="/api/v1")
app.include_router(posts_router, prefix="/api/v1")
app.include_router(comments_router, prefix="/api/v1")
app.include_router(feedback_router, prefix="/api/v1")
app.include_router(metrics_router, prefix="/api/v1")


@app.get("/health")
async def health() -> dict[str, str]:
    return {
        "status": "ok",
        "service": settings.app_name,
        "environment": settings.environment,
    }
