"""Pytest fixtures: isolated test database and test credentials.

Environment variables are set BEFORE importing the application so the
app's database engine and user loader pick up the test configuration.
"""

import json
import os
import tempfile

_TEST_DB_DIR = tempfile.mkdtemp(prefix="fintrust_test_")
_TEST_INDEX_DIR = tempfile.mkdtemp(prefix="fintrust_policy_idx_")
os.environ["DATABASE_URL"] = f"sqlite:///{_TEST_DB_DIR}/test_fintrust.db"
os.environ["CHECKPOINT_DB"] = f"{_TEST_DB_DIR}/checkpoints.sqlite"
os.environ["ADK_SESSION_DB"] = f"{_TEST_DB_DIR}/adk_sessions.db"
os.environ["LLM_PROVIDER"] = "mock"
os.environ["EMBEDDING_PROVIDER"] = "local"
os.environ["POLICY_INDEX_DIR"] = _TEST_INDEX_DIR
os.environ.setdefault("POLICIES_DIR", "data/policies")
os.environ["FINTRUST_USERS"] = json.dumps(
    [
        {
            "username": "cust_alice",
            "password": "alice-test-pass",
            "role": "customer",
            "customer_id": "CUST-1024",
        },
        {
            "username": "cust_bob",
            "password": "bob-test-pass",
            "role": "customer",
            "customer_id": "CUST-2048",
        },
        {
            "username": "analyst_neha",
            "password": "analyst-test-pass",
            "role": "analyst",
            "assigned_cases": ["BFS-FRD-1001"],
        },
        {
            "username": "admin_root",
            "password": "admin-test-pass",
            "role": "admin",
        },
    ]
)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.database.database import Base, engine  # noqa: E402
from app.database.seed import seed_reference_case  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db():
    """Reset the database and reseed the reference case for each test."""
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    seed_reference_case()
    yield


@pytest.fixture
def client() -> TestClient:
    """Test client for the FastAPI app (uses the isolated test DB)."""
    return TestClient(app)


@pytest.fixture(scope="session")
def policy_index_dir() -> str:
    """Session-scoped: index the real synthetic policies once.

    Returns the path of the populated vector index directory. The index
    is rebuilt once per test session, into the dir ``POLICY_INDEX_DIR``
    points to.
    """
    from app.services.policy_indexer import index_policies

    index_policies(policies_dir="data/policies", persist_dir=_TEST_INDEX_DIR)
    return _TEST_INDEX_DIR
