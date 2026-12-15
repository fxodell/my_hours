from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.api import auth, companies, clients, locations, service_types, employees, timesheets, pay_periods, reports, site_requests, pto

app = FastAPI(
    title=settings.app_name,
    description="Employee timesheet management system",
    version="0.1.0",
    # API docs only in debug (development); hidden on the live site.
    docs_url="/api/docs" if settings.debug else None,
    redoc_url="/api/redoc" if settings.debug else None,
    openapi_url="/api/openapi.json" if settings.debug else None,
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r".*" if settings.debug else None,
    allow_origins=settings.cors_origins if not settings.debug else [],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include routers
app.include_router(auth.router, prefix="/api")
app.include_router(companies.router, prefix="/api")
app.include_router(clients.router, prefix="/api")
app.include_router(locations.router, prefix="/api")
app.include_router(service_types.router, prefix="/api")
app.include_router(employees.router, prefix="/api")
app.include_router(timesheets.router, prefix="/api")
app.include_router(pay_periods.router, prefix="/api")
app.include_router(reports.router, prefix="/api")
app.include_router(site_requests.router, prefix="/api")
app.include_router(pto.router, prefix="/api")


@app.get("/api/health")
async def health_check():
    return {"status": "healthy"}


@app.get("/")
async def root():
    return {
        "app": settings.app_name,
        "version": "0.1.0",
        "docs": "/api/docs",
    }


@app.get("/api")
async def api_root():
    # Provide a stable "API root" endpoint for health/test clients.
    return {
        "name": settings.app_name,
        "version": "0.1.0",
        "docs": "/api/docs",
        "message": "API root",
    }
