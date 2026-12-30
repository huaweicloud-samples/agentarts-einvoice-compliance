from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from tortoise.contrib.fastapi import register_tortoise

from app.config import settings
from app.database import TORTOISE_ORM, get_checkpointer
from app.routers.invoices import router as invoices_router


@asynccontextmanager
async def lifespan(application: FastAPI):
    try:
        await get_checkpointer().ensure_setup()
    except Exception:
        # Allow app startup even if DB is temporarily unreachable during health probe
        pass
    yield


def create_app() -> FastAPI:
    application = FastAPI(
        title=settings.PROJECT_NAME,
        version=settings.VERSION,
        description="e-Invoice Compliance Pipeline powered by LangGraph, Multimodal LLM OCR, and AgentArts.",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_tortoise(
        application,
        config=TORTOISE_ORM,
        generate_schemas=True,
        add_exception_handlers=True,
    )

    @application.get("/ping", tags=["Health"])
    def ping():
        return {"status": "Healthy"}

    @application.post("/", include_in_schema=False)
    @application.post("/invocations", include_in_schema=False)
    async def runtime_invoke(payload: dict | None = None):
        """AgentArts runtime invocation endpoint.

        The e-Invoice web UI and REST API use /api/*; this endpoint keeps the
        AgentArts runtime invocation contract healthy and returns a lightweight
        acknowledgement.
        """
        return {
            "status": "ok",
            "service": settings.PROJECT_NAME,
            "message": "e-Invoice compliance service is running",
            "payload": payload,
        }

    @application.get(f"{settings.API_PREFIX}/health", tags=["Health"])
    def health():
        is_local_db = settings.POSTGRES_HOST in ("127.0.0.1", "localhost", "")
        obs_enabled = bool(settings.OBS_BUCKET and settings.OBS_AK and settings.OBS_SK)
        gateway_active = (
            settings.TAX_GATEWAY_MODE == "gateway"
            and bool(settings.AGENTARTS_GATEWAY_URL)
        )
        return {
            "status": "ok",
            "project": settings.PROJECT_NAME,
            "version": settings.VERSION,
            "vision_model": settings.VISION_MODEL_NAME,
            "vision_base_url": settings.VISION_MODEL_BASE_URL,
            "region": settings.AGENTARTS_REGION,
            "tax_gateway_mode": settings.TAX_GATEWAY_MODE,
            "gateway_active": gateway_active,
            "obs_enabled": obs_enabled,
            "obs_bucket": settings.OBS_BUCKET or "",
            "db_mode": "local" if is_local_db else "online",
        }

    application.include_router(invoices_router, prefix=settings.API_PREFIX)
    return application


app = create_app()
