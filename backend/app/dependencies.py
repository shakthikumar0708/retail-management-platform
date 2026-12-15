import uuid
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_db
from .models import Branch, BusinessMembership, User, UserBranchAccess
from .security import decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)
ROLE_PERMISSIONS = {
    "admin": {"business:read", "branches:read", "branches:write", "members:read", "members:write", "products:read", "products:write", "inventory:read", "inventory:write", "sales:read", "sales:write", "reports:read"},
    "owner": {"business:read", "branches:read", "branches:write", "members:read", "members:write", "products:read", "products:write", "inventory:read", "inventory:write", "sales:read", "sales:write", "reports:read"},
    "manager": {"business:read", "branches:read", "products:read", "inventory:read", "inventory:write", "sales:read", "sales:write", "reports:read"},
    "cashier": {"business:read", "branches:read", "products:read", "inventory:read", "sales:read", "sales:write"},
    "staff": {"business:read", "branches:read", "products:read", "inventory:read", "sales:read"},
}


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    db: Annotated[Session, Depends(get_db)],
) -> User:
    unauthorized = HTTPException(401, "Authentication required.", headers={"WWW-Authenticate": "Bearer"})
    if credentials is None:
        raise unauthorized
    try:
        claims = decode_access_token(credentials.credentials)
        if "business_id" not in claims or "branch_id" not in claims:
            raise ValueError("Missing signed scope claims.")
        user_id = uuid.UUID(claims["sub"])
        token_version = int(claims["ver"])
        scope_business_id = uuid.UUID(claims["business_id"]) if claims.get("business_id") else None
        scope_branch_id = uuid.UUID(claims["branch_id"]) if claims.get("branch_id") else None
        owner_access = claims["owner_access"]
        if not isinstance(owner_access, bool):
            raise ValueError("Invalid owner access claim.")
        if owner_access and (scope_business_id is not None or scope_branch_id is not None):
            raise ValueError("Invalid owner scope.")
        if not owner_access and (scope_business_id is None) != (scope_branch_id is None):
            raise ValueError("Incomplete branch scope.")
    except (jwt.PyJWTError, ValueError, TypeError, KeyError):
        raise unauthorized
    user = db.get(User, user_id)
    if user is None or user.status != "active" or user.token_version != token_version:
        raise unauthorized
    # These are per-request attributes derived only from the signed access token.
    user.auth_owner_access = owner_access
    user.auth_scope_business_id = scope_business_id
    user.auth_scope_branch_id = scope_branch_id
    return user


def get_membership(db: Session, user: User, business_id: uuid.UUID) -> BusinessMembership:
    if getattr(user, "auth_owner_access", False) is True:
        allowed_role = BusinessMembership.role.in_({"owner", "admin"})
    else:
        allowed_role = True
    query = select(BusinessMembership).where(
        BusinessMembership.business_id == business_id,
        BusinessMembership.user_id == user.id,
        BusinessMembership.status == "active",
        allowed_role,
    )
    scoped_business_id = getattr(user, "auth_scope_business_id", None)
    owner_access = getattr(user, "auth_owner_access", None)
    if owner_access is False and scoped_business_id is not None and scoped_business_id != business_id:
        raise HTTPException(status_code=404, detail="Business not found.")
    membership = db.scalar(query)
    if membership is None:
        raise HTTPException(status_code=404, detail="Business not found.")
    membership._auth_user_context = (
        scoped_business_id,
        getattr(user, "auth_scope_branch_id", None),
        owner_access is True,
    )
    return membership


def require_permission(membership: BusinessMembership, permission: str) -> None:
    if permission not in ROLE_PERMISSIONS.get(membership.role, set()):
        raise HTTPException(status_code=403, detail="You do not have permission to perform this action.")


def ensure_branch_access(db: Session, membership: BusinessMembership, branch_id: uuid.UUID) -> Branch:
    branch = db.scalar(select(Branch).where(Branch.id == branch_id, Branch.business_id == membership.business_id))
    if branch is None:
        raise HTTPException(status_code=404, detail="Branch not found.")
    if branch.status != "active":
        raise HTTPException(status_code=409, detail="This branch is not active.")

    user_context = getattr(membership, "_auth_user_context", None)
    # The user context is also enforced in scoped_branch_ids for list/report routes.
    if membership.role not in {"owner", "admin"}:
        access = db.get(UserBranchAccess, (membership.business_id, membership.id, branch_id))
        if access is None:
            raise HTTPException(status_code=403, detail="You do not have access to this branch.")
    if user_context is not None:
        active_business_id, active_branch_id, owner_access = user_context
        if active_business_id is not None and active_business_id != membership.business_id:
            raise HTTPException(status_code=403, detail="This login is restricted to another business.")
        if active_branch_id is not None and active_branch_id != branch_id:
            raise HTTPException(status_code=403, detail="This login is restricted to a different branch.")
    return branch


def scoped_branch_ids(db: Session, membership: BusinessMembership) -> list[uuid.UUID] | None:
    user_context = getattr(membership, "_auth_user_context", None)
    if user_context is not None:
        active_business_id, active_branch_id, owner_access = user_context
        if owner_access and membership.role in {"owner", "admin"}:
            return None
        if active_business_id is not None and active_business_id != membership.business_id:
            return []
        if active_branch_id is not None:
            # Re-check assignment on every read. A token must not preserve branch access
            # after an owner removes the employee's branch assignment.
            assigned_branch = db.scalar(select(UserBranchAccess.branch_id).join(
                Branch,
                (Branch.id == UserBranchAccess.branch_id)
                & (Branch.business_id == UserBranchAccess.business_id),
            ).where(
                UserBranchAccess.business_id == membership.business_id,
                UserBranchAccess.membership_id == membership.id,
                UserBranchAccess.branch_id == active_branch_id,
                Branch.status == "active",
            ))
            return [active_branch_id] if assigned_branch is not None else []

    if membership.role in {"owner", "admin"}:
        return None
    return list(db.scalars(select(UserBranchAccess.branch_id).where(
        UserBranchAccess.business_id == membership.business_id,
        UserBranchAccess.membership_id == membership.id,
    )).all())
