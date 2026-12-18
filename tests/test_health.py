"""Tests for the root and health endpoints of the FastAPI application."""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_root() -> None:
    """The root endpoint returns the application name and running status."""
    response = client.get("/")

    assert response.status_code == 200
    assert response.json() == {
        "application": "FinTrust Bank AI",
        "status": "running",
    }


def test_health() -> None:
    """The health endpoint reports the service as healthy."""
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "healthy"}
