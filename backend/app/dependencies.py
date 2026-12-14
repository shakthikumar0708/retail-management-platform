import uuid
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_db
from .models import Branch, BusinessMembership, User, UserBranchAccess
from .security import decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)
ROLE_PERMISSIONS = {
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
        user_id = uuid.UUID(claims["sub"])
        token_version = int(claims["ver"])
    except (jwt.PyJWTError, ValueError, TypeError, KeyError):
        raise unauthorized
    user = db.get(User, user_id)
    if user is None or user.status != "active" or user.token_version != token_version:
        raise unauthorized
    return user

def get_membership(db: Session, user: User, business_id: uuid.UUID) -> BusinessMembership:
    membership = db.scalar(select(BusinessMembership).where(
        BusinessMembership.business_id == business_id,
        BusinessMembership.user_id == user.id,
        BusinessMembership.status == "active",
    ))
    if membership is None:
        raise HTTPException(status_code=404, detail="Business not found.")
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
    if membership.role != "owner":
        access = db.get(UserBranchAccess, (membership.business_id, membership.id, branch_id))
        if access is None:
            raise HTTPException(status_code=403, detail="You do not have access to this branch.")
    return branch

def scoped_branch_ids(db: Session, membership: BusinessMembership) -> list[uuid.UUID] | None:
    if membership.role == "owner":
        return None
    return list(db.scalars(select(UserBranchAccess.branch_id).where(
        UserBranchAccess.business_id == membership.business_id,
        UserBranchAccess.membership_id == membership.id,
    )).all())
