from fastapi import FastAPI

from mall_service.api.orders import router as orders_router
from mall_service.api.router import api_router
from mall_service.core.config import get_settings


def create_app() -> FastAPI:
    app = FastAPI(
        title="Mall Mock Service",
        description="Deterministic commerce API used by the mall agent.",
        version="0.1.0",
    )
    app.include_router(api_router, prefix="/api/v1")
    app.include_router(orders_router, prefix="/api/v1")
    @app.get("/", include_in_schema=False)
    def root() -> dict[str, str]:
        return {"service": get_settings().app_name, "docs": "/docs"}

    return app


app = create_app()
