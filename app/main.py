"""FastAPI application entrypoint for FinTrust Bank AI.

This module wires the API routers into the FastAPI application and
initializes the SQLite database plus the synthetic reference case on
startup.
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.analysis import router as analysis_router
from app.api.cases import router as cases_router
from app.api.evidence import router as evidence_router
from app.api.investigations import router as investigations_router
from app.api.routes import router as root_router
from app.database.database import init_db
from app.database.seed import seed_reference_case


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize the database and seed synthetic data on startup."""
    init_db()
    seed_reference_case()
    yield


app = FastAPI(
    title="FinTrust Bank AI",
    description=(
        "AI-powered banking fraud investigation and dispute resolution "
        "system. Educational project using synthetic data only."
    ),
    version="0.2.0",
    lifespan=lifespan,
)

app.include_router(root_router)
app.include_router(cases_router)
app.include_router(evidence_router)
app.include_router(analysis_router)
app.include_router(investigations_router)
