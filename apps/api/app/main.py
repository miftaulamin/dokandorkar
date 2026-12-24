from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from .config import settings
from .db import SessionLocal
from .routers import categories, orders, products, stock, uploads

settings.uploads_dir.mkdir(parents=True, exist_ok=True)

app = FastAPI(
    title="Dokandorkar API",
    version="0.1.0",
    description="Backend for the Dokandorkar ecommerce SaaS — merchant dashboard, storefront and mobile.",
)

# Dev-friendly CORS; tighten to known origins when auth/cookies are added.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(products.router)
app.include_router(categories.router)
app.include_router(orders.router)
app.include_router(stock.router)
app.include_router(uploads.router)
app.mount("/uploads", StaticFiles(directory=str(settings.uploads_dir)), name="uploads")


@app.get("/api/health", tags=["meta"])
def health():
    try:
        with SessionLocal() as db:
            db.execute(text("select 1"))
    except Exception as exc:  # pragma: no cover - surfaced as 503 for ops
        return JSONResponse(status_code=503, content={"status": "degraded", "database": str(exc)[:160]})
    return {"status": "ok", "database": "ok", "env": settings.app_env}


@app.get("/", include_in_schema=False)
def dashboard():
    """Serve the merchant dashboard prototype on the same origin as the API."""
    if settings.dashboard_file.exists():
        return FileResponse(settings.dashboard_file)
    return JSONResponse(
        status_code=404,
        content={"detail": "Dashboard not found", "expected": str(settings.dashboard_file)},
    )
