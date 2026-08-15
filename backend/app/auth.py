"""FR-17: authentication for write actions.

Single authenticated operator role (no RBAC tiers -- explicit PRD
non-goal): a request's Bearer token must match `settings.api_auth_token`.
Read endpoints (`api.py`) don't depend on this; every write endpoint does.
"""

from __future__ import annotations

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import settings

_bearer_scheme = HTTPBearer(auto_error=False)


def require_operator(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> str:
    """FastAPI dependency for write endpoints. Returns an operator
    identifier (the token itself, for `decided_by`/audit purposes) or
    raises 401."""
    if credentials is None or credentials.scheme.lower() != "bearer" or credentials.credentials != settings.api_auth_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="missing or invalid bearer token")
    return "operator"
