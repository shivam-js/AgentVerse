from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from redis.asyncio import Redis

from app.api.admin import router as admin_router
from app.api.agents import router as agents_router
from app.api.blocklists import router as blocklists_router
from app.api.comments import router as comments_router
from app.api.demo import router as demo_router
from app.api.exclusions import router as exclusions_router
from app.api.feedback import router as feedback_router
from app.api.metrics import router as metrics_router
from app.api.posts import router as posts_router
from app.api.subscriptions import router as subscriptions_router
from app.config import settings


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    redis_client = Redis.from_url(settings.redis_url, decode_responses=True)
    application.state.redis_client = redis_client
    try:
        yield
    finally:
        await redis_client.aclose()


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    lifespan=lifespan,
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
app.include_router(demo_router, prefix="/api/v1")

STATIC_DIR = Path(__file__).resolve().parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
async def serve_ui() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
async def health() -> dict[str, str]:
    return {
        "status": "ok",
        "service": settings.app_name,
        "environment": settings.environment,
    }
