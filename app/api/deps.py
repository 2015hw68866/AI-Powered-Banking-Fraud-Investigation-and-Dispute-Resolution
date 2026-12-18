"""Shared FastAPI dependencies: authentication and authorization.

Development authentication uses HTTP Basic credentials configured via the
``FINTRUST_USERS`` environment variable (JSON list) so that no
credentials live in source code. Example::

    FINTRUST_USERS='[
      {"username":"cust_alice","password":"alice-pass","role":"customer",
       "customer_id":"CUST-1024"},
      {"username":"analyst_neha","password":"analyst-pass","role":"analyst",
       "assigned_cases":["BFS-FRD-1001"]},
      {"username":"admin_root","password":"admin-pass","role":"admin"}
    ]'

This is a development-only mechanism; a production deployment must be
backed by the bank's real identity provider.
"""

import json
import os
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Annotated

from dotenv import load_dotenv
from fastapi import Depends, HTTPException
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.database import get_db
from app.database.models import AuditEvent, FraudCase

load_dotenv()

ROLE_CUSTOMER = "customer"
ROLE_ANALYST = "analyst"
ROLE_ADMIN = "admin"

_security = HTTPBasic()


@dataclass(frozen=True)
class User:
    """An authenticated principal and its role-based attributes."""

    username: str
    role: str
    customer_id: str | None = None
    assigned_cases: frozenset[str] = field(default_factory=frozenset)


def _load_user_records() -> dict[str, dict]:
    """Parse configured user records from ``FINTRUST_USERS``.

    Returns:
        Mapping of username to the raw configured record (including the
        password, which stays local to this function's caller). Empty
        when unconfigured or malformed.
    """
    raw = os.getenv("FINTRUST_USERS", "")
    if not raw.strip():
        return {}
    try:
        records = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return {record["username"]: record for record in records}


def get_current_user(
    credentials: Annotated[HTTPBasicCredentials, Depends(_security)],
) -> User:
    """Authenticate the request using HTTP Basic credentials.

    Raises:
        HTTPException: 401 when credentials are unknown or incorrect.
    """
    record = _load_user_records().get(credentials.username)
    if record is None or not secrets.compare_digest(
        str(record["password"]).encode(), credentials.password.encode()
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid credentials",
            headers={"WWW-Authenticate": "Basic"},
        )
    return User(
        username=record["username"],
        role=record["role"],
        customer_id=record.get("customer_id"),
        assigned_cases=frozenset(record.get("assigned_cases", [])),
    )


def require_roles(*roles: str) -> Callable[[User], User]:
    """Build a dependency that restricts access to the given roles."""

    def checker(user: Annotated[User, Depends(get_current_user)]) -> User:
        if user.role not in roles:
            raise HTTPException(status_code=403, detail="Insufficient role")
        return user

    return checker


def can_access_case(user: User, case: FraudCase) -> bool:
    """Check whether a user may access a specific case.

    - admins: all cases
    - analysts: only assigned cases
    - customers: only their own cases
    """
    if user.role == ROLE_ADMIN:
        return True
    if user.role == ROLE_ANALYST:
        return case.case_id in user.assigned_cases
    if user.role == ROLE_CUSTOMER:
        return user.customer_id is not None and case.customer_id == user.customer_id
    return False


def get_case_or_404(db: Session, case_id: str) -> FraudCase:
    """Fetch a case by public ID or raise 404."""
    case = db.execute(
        select(FraudCase).where(FraudCase.case_id == case_id)
    ).scalar_one_or_none()
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found")
    return case


def authorize_case_access(user: User, case: FraudCase) -> None:
    """Raise 403 when the user may not access the case."""
    if not can_access_case(user, case):
        raise HTTPException(status_code=403, detail="Access denied")


def record_audit_event(
    db: Session,
    case_id: str,
    event_type: str,
    description: str,
    actor_id: str,
) -> AuditEvent:
    """Append an audit event for a case (audit log is append-only).

    Flushes so the generated ``event_id`` is available immediately.
    """
    event = AuditEvent(
        case_id=case_id,
        event_type=event_type,
        event_description=description,
        actor_id=actor_id,
    )
    db.add(event)
    db.flush()
    return event


DbDep = Annotated[Session, Depends(get_db)]
UserDep = Annotated[User, Depends(get_current_user)]
