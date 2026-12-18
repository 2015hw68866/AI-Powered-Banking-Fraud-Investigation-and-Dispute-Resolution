"""API route definitions for the FinTrust Bank AI application."""

from fastapi import APIRouter

from app.models.schemas import HealthResponse, RootResponse

router = APIRouter()


@router.get("/", response_model=RootResponse)
def read_root() -> RootResponse:
    """Return basic application information.

    Returns:
        RootResponse: Application name and running status.
    """
    return RootResponse(application="FinTrust Bank AI", status="running")


@router.get("/health", response_model=HealthResponse)
def health_check() -> HealthResponse:
    """Return the health status of the service.

    Returns:
        HealthResponse: Service health status.
    """
    return HealthResponse(status="healthy")
