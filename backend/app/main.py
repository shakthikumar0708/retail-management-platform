import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import Cookie, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from sqlalchemy import select, or_
from sqlalchemy.exc import IntegrityError
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from .db import get_db
from .dependencies import (
    ensure_branch_access, get_current_user, get_membership, require_permission, scoped_branch_ids,
)
from .models import AuditLog, AuthSession, Branch, BranchInventory, Business, BusinessMembership, MemberInvitation, Product, User, UserBranchAccess
from .schemas import (
    AcceptInvitationRequest, BranchCreate, BusinessCreate, InventoryUpsert, LoginRequest,
    MemberBranchesUpdate, MemberInviteCreate, MemberStatusUpdate, ProductCreate, ProductUpdate, RegisterRequest,
)
from .security import DUMMY_PASSWORD_HASH, create_access_token, hash_password, verify_password
from .settings import settings

def trusted_proxy_client_ip(request: Request) -> str:
    # Only trust X-Real-IP when this API is deployed behind a proxy you control.
    # The supplied Docker Compose file binds the API to loopback and Nginx overwrites this header.
    if settings.trust_proxy_headers:
        return request.headers.get("x-real-ip") or get_remote_address(request)
    return get_remote_address(request)


limiter = Limiter(key_func=trusted_proxy_client_ip, storage_uri=settings.rate_limit_storage_uri)
app = FastAPI(
    title=settings.app_name,
    version="0.2.0",
    description="Tenant-scoped API for retail businesses, branches, team access and products.",
    docs_url=None if settings.app_env == "production" else "/docs",
    redoc_url=None if settings.app_env == "production" else "/redoc",
    openapi_url=None if settings.app_env == "production" else "/openapi.json",
)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(settings.trusted_hosts))
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
    max_age=600,
)


@app.on_event("startup")
def validate_runtime_configuration() -> None:
    settings.validate()


@app.exception_handler(IntegrityError)
async def handle_integrity_error(request: Request, exc: IntegrityError):
    # Never return database constraint names or SQL details to public clients.
    return JSONResponse(status_code=409, content={"detail": "The requested record conflicts with existing data."})


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Cache-Control"] = "no-store"
    if settings.app_env == "production":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
    return response


Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]


REFRESH_COOKIE_NAME = "retailos_refresh"
REFRESH_COOKIE_PATH = "/api/v1/auth"


def set_refresh_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=token,
        max_age=settings.refresh_session_ttl_days * 24 * 60 * 60,
        httponly=True,
        secure=settings.app_env == "production",
        samesite="lax",
        path=REFRESH_COOKIE_PATH,
    )


def clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path=REFRESH_COOKIE_PATH,
        secure=settings.app_env == "production",
        httponly=True,
        samesite="lax",
    )


def issue_auth_session(
    db: Session,
    response: Response,
    user: User,
    *,
    owner_access: bool,
    business_id: uuid.UUID | None = None,
    branch_id: uuid.UUID | None = None,
) -> dict:
    if owner_access and (business_id is not None or branch_id is not None):
        raise ValueError("Owner-wide sessions cannot carry a branch restriction.")
    if not owner_access and (business_id is None or branch_id is None):
        raise ValueError("Branch sessions require a business and branch.")

    refresh_token = secrets.token_urlsafe(48)
    now = datetime.now(timezone.utc)
    session = AuthSession(
        user_id=user.id,
        refresh_token_hash=hashlib.sha256(refresh_token.encode("utf-8")).hexdigest(),
        business_id=business_id,
        branch_id=branch_id,
        owner_access=owner_access,
        token_version=user.token_version,
        expires_at=now + timedelta(days=settings.refresh_session_ttl_days),
    )
    db.add(session)
    db.commit()
    access_token, expires_at = create_access_token(
        user.id, user.token_version,
        business_id=business_id,
        branch_id=branch_id,
        owner_access=owner_access,
    )
    set_refresh_cookie(response, refresh_token)
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "expires_at": expires_at,
        "user": {"id": str(user.id), "email": user.email, "full_name": user.full_name},
    }


def audit(db: Session, business_id: uuid.UUID, actor_id: uuid.UUID | None, action: str, entity_type: str, entity_id: uuid.UUID | None = None, branch_id: uuid.UUID | None = None, metadata: dict | None = None) -> None:
    db.add(AuditLog(
        business_id=business_id, actor_user_id=actor_id, branch_id=branch_id,
        action=action, entity_type=entity_type, entity_id=entity_id, metadata_json=metadata or {},
    ))


def commit_or_conflict(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="The requested record conflicts with existing data.")


def membership_or_404(db: Session, user: User, business_id: uuid.UUID) -> BusinessMembership:
    return get_membership(db, user, business_id)


def product_json(product: Product) -> dict:
    return {
        "id": str(product.id), "business_id": str(product.business_id), "sku": product.sku,
        "barcode": product.barcode, "name": product.name, "category": product.category,
        "description": product.description, "unit_price": str(product.unit_price),
        "tax_rate": str(product.tax_rate), "active": product.active,
        "created_at": product.created_at.isoformat() if product.created_at else None,
        "updated_at": product.updated_at.isoformat() if product.updated_at else None,
    }


@app.get("/health", tags=["system"])
def health():
    return {"status": "ok", "service": settings.app_name, "environment": settings.app_env}


@app.post("/api/v1/auth/register", status_code=201, tags=["authentication"])
@limiter.limit("3/hour")
def register(request: Request, payload: RegisterRequest, db: Db, response: Response):
    email = payload.email.lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status_code=409, detail="An account with this email already exists.")
    user = User(
        email=email, full_name=payload.owner_full_name, mobile=payload.mobile,
        password_hash=hash_password(payload.password),
    )
    business = Business(name=payload.business_name, operating_mode="single_store")
    db.add_all([user, business])
    db.flush()
    branch = Branch(
        business_id=business.id, code="MAIN", name=payload.first_branch_name,
        status="active", address={},
    )
    membership = BusinessMembership(business_id=business.id, user_id=user.id, role="owner", status="active")
    db.add_all([branch, membership])
    db.flush()
    audit(db, business.id, user.id, "business.registered", "business", business.id)
    commit_or_conflict(db)
    session_payload = issue_auth_session(db, response, user, owner_access=True)
    return {
        **session_payload,
        "business": {"id": str(business.id), "name": business.name, "operating_mode": business.operating_mode},
        "first_branch": {"id": str(branch.id), "name": branch.name, "code": branch.code},
    }


@app.post("/api/v1/auth/login", tags=["authentication"])
@limiter.limit("5/minute")
def login(request: Request, payload: LoginRequest, db: Db, response: Response):
    user = db.scalar(select(User).where(User.email == payload.email.lower()))
    stored_hash = user.password_hash if user else DUMMY_PASSWORD_HASH
    password_ok = verify_password(payload.password, stored_hash)
    if user is None or not password_ok or user.status != "active":
        raise HTTPException(status_code=401, detail="Email or password is incorrect.")

    owner_access = False
    scoped_business_id = None
    scoped_branch_id = None

    if payload.branch_id is not None:
        branch = db.get(Branch, payload.branch_id)
        membership = None
        if branch is not None and branch.status == "active":
            membership = db.scalar(select(BusinessMembership).where(
                BusinessMembership.business_id == branch.business_id,
                BusinessMembership.user_id == user.id,
                BusinessMembership.status == "active",
            ))
        if membership is None:
            raise HTTPException(status_code=401, detail="Email, password or branch ID is incorrect.")
        if membership.role == "owner":
            # Owner credentials always retain owner-wide access, even if a branch ID is entered.
            owner_access = True
        else:
            branch_access = db.get(UserBranchAccess, (membership.business_id, membership.id, branch.id))
            if branch_access is None:
                raise HTTPException(status_code=401, detail="Email, password or branch ID is incorrect.")
            scoped_business_id = branch.business_id
            scoped_branch_id = branch.id
    else:
        has_owner_membership = db.scalar(select(BusinessMembership.id).where(
            BusinessMembership.user_id == user.id,
            BusinessMembership.role == "owner",
            BusinessMembership.status == "active",
        ))
        if has_owner_membership:
            owner_access = True
        else:
            raise HTTPException(
                status_code=422,
                detail="Branch ID is required for manager and cashier sign-in. Ask the business owner for your assigned branch ID.",
            )

    session_payload = issue_auth_session(
        db, response, user,
        owner_access=owner_access,
        business_id=scoped_business_id,
        branch_id=scoped_branch_id,
    )
    return session_payload


@app.post("/api/v1/auth/refresh", tags=["authentication"])
@limiter.limit("30/minute")
def refresh_session(
    request: Request,
    db: Db,
    response: Response,
    refresh_token: Annotated[str | None, Cookie(alias=REFRESH_COOKIE_NAME)] = None,
):
    unauthorized = HTTPException(status_code=401, detail="Your session has expired. Please sign in again.")
    if not refresh_token:
        clear_refresh_cookie(response)
        raise unauthorized

    token_hash = hashlib.sha256(refresh_token.encode("utf-8")).hexdigest()
    origin = None
    # The refresh endpoint authenticates by cookie, so reject cross-origin use explicitly.
    # Business-changing API requests use bearer tokens and are not cookie-authenticated.
    origin = request.headers.get("origin")
    if origin is not None and origin not in settings.cors_origins:
        raise HTTPException(status_code=403, detail="Cross-origin session refresh is not allowed.")

    session = db.scalar(select(AuthSession).where(
        AuthSession.refresh_token_hash == token_hash,
        AuthSession.revoked_at.is_(None),
    ).with_for_update())
    if session is None:
        clear_refresh_cookie(response)
        raise unauthorized

    expiry = session.expires_at
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)
    now = datetime.now(timezone.utc)
    user = db.get(User, session.user_id)
    if expiry <= now or user is None or user.status != "active" or user.token_version != session.token_version:
        session.revoked_at = now
        db.commit()
        clear_refresh_cookie(response)
        raise unauthorized

    # Rotate the refresh secret on every use; only its SHA-256 hash is stored.
    rotated_token = secrets.token_urlsafe(48)
    session.refresh_token_hash = hashlib.sha256(rotated_token.encode("utf-8")).hexdigest()
    # expires_at is an absolute limit from login, not extended by silent background refreshes.
    session.last_used_at = now
    db.commit()

    access_token, expires_at = create_access_token(
        user.id, user.token_version,
        business_id=session.business_id,
        branch_id=session.branch_id,
        owner_access=session.owner_access,
    )
    set_refresh_cookie(response, rotated_token)
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "expires_at": expires_at,
        "user": {"id": str(user.id), "email": user.email, "full_name": user.full_name},
    }


@app.post("/api/v1/auth/logout", tags=["authentication"])
def logout(db: Db, user: CurrentUser, response: Response):
    user.token_version += 1
    now = datetime.now(timezone.utc)
    db.query(AuthSession).filter(
        AuthSession.user_id == user.id,
        AuthSession.revoked_at.is_(None),
    ).update({AuthSession.revoked_at: now}, synchronize_session=False)
    db.commit()
    clear_refresh_cookie(response)
    return {"message": "Signed out. Active sessions and access tokens have been revoked."}


@app.get("/api/v1/auth/me", tags=["authentication"])
def me(db: Db, user: CurrentUser):
    query = select(BusinessMembership, Business).join(Business, Business.id == BusinessMembership.business_id).where(
        BusinessMembership.user_id == user.id,
        BusinessMembership.status == "active",
        Business.archived_at.is_(None),
    )

    owner_access = getattr(user, "auth_owner_access", None)
    scoped_business_id = getattr(user, "auth_scope_business_id", None)
    scoped_branch_id = getattr(user, "auth_scope_branch_id", None)
    if owner_access is True:
        query = query.where(BusinessMembership.role == "owner")
    elif scoped_business_id is not None:
        query = query.where(Business.id == scoped_business_id)

    rows = db.execute(query).all()
    businesses = []
    for membership, business in rows:
        membership._auth_user_context = (scoped_business_id, scoped_branch_id, owner_access is True)
        branches = db.scalars(select(Branch).where(
            Branch.business_id == business.id, Branch.status != "archived"
        ).order_by(Branch.name)).all()
        accessible = scoped_branch_ids(db, membership)
        if accessible is not None:
            branches = [b for b in branches if b.id in accessible]
        businesses.append({
            "id": str(business.id), "name": business.name, "role": membership.role,
            "operating_mode": business.operating_mode,
            "branches": [{"id": str(b.id), "name": b.name, "code": b.code, "status": b.status} for b in branches],
        })
    return {
        "user": {"id": str(user.id), "email": user.email, "full_name": user.full_name},
        "businesses": businesses,
        "access_mode": "owner_all_branches" if owner_access is True else ("single_branch" if scoped_branch_id else "assigned_branches"),
        "active_branch_id": str(scoped_branch_id) if scoped_branch_id else None,
    }


@app.post("/api/v1/businesses", status_code=201, tags=["businesses"])
def create_business(payload: BusinessCreate, db: Db, user: CurrentUser):
    if getattr(user, "auth_owner_access", False) is not True:
        raise HTTPException(status_code=403, detail="Only an owner-wide login can create another business.")
    active_owner = db.scalar(select(BusinessMembership.id).where(
        BusinessMembership.user_id == user.id,
        BusinessMembership.role == "owner",
        BusinessMembership.status == "active",
    ))
    if active_owner is None:
        raise HTTPException(status_code=403, detail="An active owner membership is required to create another business.")
    business = Business(name=payload.business_name, operating_mode="single_store")
    db.add(business)
    db.flush()
    branch = Branch(business_id=business.id, code=f"BR-{uuid.uuid4().hex[:6].upper()}", name=payload.first_branch_name)
    membership = BusinessMembership(business_id=business.id, user_id=user.id, role="owner", status="active")
    db.add_all([branch, membership])
    db.flush()
    audit(db, business.id, user.id, "business.created", "business", business.id)
    commit_or_conflict(db)
    return {"id": str(business.id), "name": business.name, "operating_mode": business.operating_mode, "first_branch": {"id": str(branch.id), "name": branch.name}}


@app.get("/api/v1/businesses/{business_id}", tags=["businesses"])
def get_business(business_id: uuid.UUID, db: Db, user: CurrentUser):
    membership = membership_or_404(db, user, business_id)
    require_permission(membership, "business:read")
    business = db.get(Business, business_id)
    if business is None or business.archived_at is not None:
        raise HTTPException(status_code=404, detail="Business not found.")
    second_branch = db.scalar(select(Branch.id).where(Branch.business_id == business_id, Branch.status == "active").offset(1).limit(1))
    mode = "multi_branch" if second_branch else "single_store"
    if business.operating_mode != mode:
        business.operating_mode = mode
        db.commit()
    return {"id": str(business.id), "name": business.name, "operating_mode": mode, "currency": business.currency, "timezone": business.timezone}


@app.get("/api/v1/businesses/{business_id}/branches", tags=["branches"])
def list_branches(business_id: uuid.UUID, db: Db, user: CurrentUser):
    membership = membership_or_404(db, user, business_id)
    require_permission(membership, "branches:read")
    query = select(Branch).where(Branch.business_id == business_id, Branch.status != "archived").order_by(Branch.name)
    allowed = scoped_branch_ids(db, membership)
    if allowed is not None:
        query = query.where(Branch.id.in_(allowed))
    branches = db.scalars(query).all()
    return {"items": [{"id": str(b.id), "name": b.name, "code": b.code, "status": b.status} for b in branches]}


@app.post("/api/v1/businesses/{business_id}/branches", status_code=201, tags=["branches"])
def create_branch(business_id: uuid.UUID, payload: BranchCreate, db: Db, user: CurrentUser):
    membership = membership_or_404(db, user, business_id)
    require_permission(membership, "branches:write")
    business = db.get(Business, business_id)
    if business is None or business.archived_at is not None:
        raise HTTPException(status_code=404, detail="Business not found.")
    branch = Branch(business_id=business_id, name=payload.name, code=payload.code, status="active")
    db.add(branch)
    db.flush()
    active_count = len(db.scalars(select(Branch.id).where(Branch.business_id == business_id, Branch.status == "active")).all())
    business.operating_mode = "multi_branch" if active_count > 1 else "single_store"
    audit(db, business_id, user.id, "branch.created", "branch", branch.id, branch.id)
    commit_or_conflict(db)
    return {"id": str(branch.id), "name": branch.name, "code": branch.code, "operating_mode": business.operating_mode}


@app.post("/api/v1/businesses/{business_id}/members/invitations", status_code=201, tags=["members"])
def create_member_invitation(business_id: uuid.UUID, payload: MemberInviteCreate, db: Db, user: CurrentUser):
    owner = membership_or_404(db, user, business_id)
    require_permission(owner, "members:write")
    if len(set(payload.branch_ids)) != len(payload.branch_ids):
        raise HTTPException(status_code=422, detail="Duplicate branch IDs are not allowed.")
    branches = db.scalars(select(Branch).where(
        Branch.business_id == business_id, Branch.id.in_(payload.branch_ids), Branch.status == "active"
    )).all()
    if len(branches) != len(payload.branch_ids):
        raise HTTPException(status_code=422, detail="One or more branches are invalid for this business.")
    email = payload.email.lower()
    existing_user = db.scalar(select(User).where(User.email == email))
    if existing_user and db.scalar(select(BusinessMembership.id).where(
        BusinessMembership.business_id == business_id, BusinessMembership.user_id == existing_user.id
    )):
        raise HTTPException(status_code=409, detail="This user already belongs to the business.")
    now = datetime.now(timezone.utc)
    pending = db.scalars(select(MemberInvitation).where(
        MemberInvitation.business_id == business_id,
        MemberInvitation.email == email,
        MemberInvitation.accepted_at.is_(None),
    )).all()
    for item in pending:
        item.expires_at = now
    raw_token = secrets.token_urlsafe(40)
    invitation = MemberInvitation(
        business_id=business_id, email=email, role=payload.role,
        token_hash=hashlib.sha256(raw_token.encode("utf-8")).hexdigest(),
        branch_ids=[str(branch.id) for branch in branches],
        invited_by=user.id, expires_at=now + timedelta(hours=48),
    )
    db.add(invitation)
    audit(db, business_id, user.id, "member.invited", "invitation", invitation.id, metadata={"role": payload.role})
    commit_or_conflict(db)
    return {
        "invitation_id": str(invitation.id), "email": invitation.email, "role": invitation.role,
        "expires_at": invitation.expires_at.isoformat(), "one_time_invitation_token": raw_token,
        "delivery_note": "Share this token only with the invited person. It is not shown again.",
    }


@app.post("/api/v1/auth/accept-invitation", status_code=201, tags=["authentication"])
@limiter.limit("5/hour")
def accept_invitation(request: Request, payload: AcceptInvitationRequest, db: Db, response: Response):
    token_hash = hashlib.sha256(payload.token.encode("utf-8")).hexdigest()
    invitation = db.scalar(select(MemberInvitation).where(MemberInvitation.token_hash == token_hash))
    now = datetime.now(timezone.utc)
    if invitation is None or invitation.accepted_at is not None:
        raise HTTPException(status_code=400, detail="Invitation is invalid or expired.")
    expiry = invitation.expires_at
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)
    if expiry <= now:
        raise HTTPException(status_code=400, detail="Invitation is invalid or expired.")
    business = db.get(Business, invitation.business_id)
    if business is None or business.archived_at is not None:
        raise HTTPException(status_code=400, detail="Invitation is invalid or expired.")
    invited_user = db.scalar(select(User).where(User.email == invitation.email))
    if invited_user is None:
        invited_user = User(
            email=invitation.email, full_name=payload.full_name,
            mobile=payload.mobile, password_hash=hash_password(payload.password),
        )
        db.add(invited_user)
        db.flush()
    elif invited_user.status != "active":
        raise HTTPException(status_code=403, detail="This account is disabled.")
    elif not verify_password(payload.password, invited_user.password_hash):
        # A valid invitation token alone must not allow takeover of an existing user account.
        raise HTTPException(status_code=401, detail="Existing account password is incorrect.")
    if db.scalar(select(BusinessMembership.id).where(
        BusinessMembership.business_id == invitation.business_id,
        BusinessMembership.user_id == invited_user.id,
    )):
        raise HTTPException(status_code=409, detail="This user already belongs to the business.")
    membership = BusinessMembership(
        business_id=invitation.business_id, user_id=invited_user.id,
        role=invitation.role, status="active",
    )
    db.add(membership)
    db.flush()
    valid_branches = db.scalars(select(Branch).where(
        Branch.business_id == invitation.business_id,
        Branch.id.in_([uuid.UUID(value) for value in invitation.branch_ids]),
        Branch.status == "active",
    )).all()
    if len(valid_branches) != len(invitation.branch_ids):
        raise HTTPException(status_code=409, detail="One or more invited branches are no longer available.")
    db.add_all([
        UserBranchAccess(business_id=invitation.business_id, membership_id=membership.id, branch_id=branch.id)
        for branch in valid_branches
    ])
    invitation.accepted_at = now
    audit(db, invitation.business_id, invited_user.id, "member.invitation_accepted", "membership", membership.id)
    commit_or_conflict(db)
    first_assigned_branch = valid_branches[0]
    session_payload = issue_auth_session(
        db, response, invited_user,
        owner_access=False,
        business_id=invitation.business_id,
        branch_id=first_assigned_branch.id,
    )
    return {
        **session_payload,
        "user": {"id": str(invited_user.id), "email": invited_user.email, "full_name": invited_user.full_name},
        "business": {"id": str(business.id), "name": business.name},
        "role": membership.role, "branch_ids": [str(branch.id) for branch in valid_branches],
    }


@app.patch("/api/v1/businesses/{business_id}/members/{membership_id}/status", tags=["members"])
def update_member_status(business_id: uuid.UUID, membership_id: uuid.UUID, payload: MemberStatusUpdate, db: Db, user: CurrentUser):
    owner = membership_or_404(db, user, business_id)
    require_permission(owner, "members:write")
    member = db.scalar(select(BusinessMembership).where(
        BusinessMembership.business_id == business_id, BusinessMembership.id == membership_id
    ))
    if member is None:
        raise HTTPException(status_code=404, detail="Member not found.")
    if member.role == "owner":
        raise HTTPException(status_code=403, detail="Owner access cannot be changed through this endpoint.")
    member.status = "active" if payload.active else "revoked"
    audit(db, business_id, user.id, "member.status_changed", "membership", member.id, metadata={"status": member.status})
    commit_or_conflict(db)
    return {"membership_id": str(member.id), "status": member.status}


@app.put("/api/v1/businesses/{business_id}/members/{membership_id}/branches", tags=["members"])
def update_member_branches(business_id: uuid.UUID, membership_id: uuid.UUID, payload: MemberBranchesUpdate, db: Db, user: CurrentUser):
    owner = membership_or_404(db, user, business_id)
    require_permission(owner, "members:write")
    if len(set(payload.branch_ids)) != len(payload.branch_ids):
        raise HTTPException(status_code=422, detail="Duplicate branch IDs are not allowed.")
    member = db.scalar(select(BusinessMembership).where(
        BusinessMembership.business_id == business_id, BusinessMembership.id == membership_id
    ))
    if member is None or member.role == "owner":
        raise HTTPException(status_code=404, detail="Member not found.")
    branches = db.scalars(select(Branch).where(
        Branch.business_id == business_id, Branch.id.in_(payload.branch_ids), Branch.status == "active"
    )).all()
    if len(branches) != len(payload.branch_ids):
        raise HTTPException(status_code=422, detail="One or more branches are invalid for this business.")
    db.query(UserBranchAccess).filter_by(business_id=business_id, membership_id=membership_id).delete()
    db.add_all([UserBranchAccess(business_id=business_id, membership_id=membership_id, branch_id=b.id) for b in branches])
    audit(db, business_id, user.id, "member.branches_changed", "membership", member.id, metadata={"branch_count": len(branches)})
    commit_or_conflict(db)
    return {"membership_id": str(member.id), "branch_ids": [str(b.id) for b in branches]}


@app.get("/api/v1/businesses/{business_id}/products", tags=["products"])
def list_products(
    business_id: uuid.UUID, db: Db, user: CurrentUser,
    search: str | None = Query(default=None, max_length=100),
    include_inactive: bool = False,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100000),
):
    membership = membership_or_404(db, user, business_id)
    require_permission(membership, "products:read")
    if include_inactive and membership.role != "owner":
        raise HTTPException(status_code=403, detail="Only the owner can view inactive catalogue items.")
    query = select(Product).where(Product.business_id == business_id)
    if not include_inactive:
        query = query.where(Product.active.is_(True))
    if search:
        term = f"%{search.strip()}%"
        query = query.where(or_(Product.name.ilike(term), Product.sku.ilike(term), Product.barcode.ilike(term)))
    query = query.order_by(Product.name).limit(limit).offset(offset)
    products = db.scalars(query).all()
    return {"items": [product_json(p) for p in products], "limit": limit, "offset": offset}


@app.post("/api/v1/businesses/{business_id}/products", status_code=201, tags=["products"])
def create_product(business_id: uuid.UUID, payload: ProductCreate, db: Db, user: CurrentUser):
    membership = membership_or_404(db, user, business_id)
    require_permission(membership, "products:write")
    product = Product(business_id=business_id, **payload.model_dump())
    db.add(product)
    db.flush()
    audit(db, business_id, user.id, "product.created", "product", product.id)
    commit_or_conflict(db)
    return product_json(product)


@app.patch("/api/v1/businesses/{business_id}/products/{product_id}", tags=["products"])
def update_product(business_id: uuid.UUID, product_id: uuid.UUID, payload: ProductUpdate, db: Db, user: CurrentUser):
    membership = membership_or_404(db, user, business_id)
    require_permission(membership, "products:write")
    product = db.scalar(select(Product).where(Product.id == product_id, Product.business_id == business_id))
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found.")
    changes = payload.model_dump(exclude_unset=True)
    for key, value in changes.items():
        setattr(product, key, value)
    audit(db, business_id, user.id, "product.updated", "product", product.id, metadata={"fields": sorted(changes)})
    commit_or_conflict(db)
    return product_json(product)


@app.put("/api/v1/businesses/{business_id}/inventory", tags=["inventory"])
def upsert_inventory(business_id: uuid.UUID, payload: InventoryUpsert, db: Db, user: CurrentUser):
    membership = membership_or_404(db, user, business_id)
    require_permission(membership, "inventory:write")
    ensure_branch_access(db, membership, payload.branch_id)
    product = db.scalar(select(Product).where(
        Product.id == payload.product_id, Product.business_id == business_id, Product.active.is_(True)
    ))
    if product is None:
        raise HTTPException(status_code=422, detail="Product not found in this business.")
    row = db.scalar(select(BranchInventory).where(
        BranchInventory.business_id == business_id, BranchInventory.branch_id == payload.branch_id,
        BranchInventory.product_id == product.id,
    ))
    if row is None:
        row = BranchInventory(
            business_id=business_id, branch_id=payload.branch_id, product_id=product.id,
            quantity=payload.quantity, reorder_level=payload.reorder_level,
        )
        db.add(row)
    else:
        row.quantity = payload.quantity
        row.reorder_level = payload.reorder_level
    db.flush()
    audit(db, business_id, user.id, "inventory.set", "branch_inventory", row.id, payload.branch_id)
    commit_or_conflict(db)
    return {"branch_id": str(payload.branch_id), "product_id": str(product.id), "quantity": str(row.quantity), "reorder_level": str(row.reorder_level)}


@app.get("/api/v1/businesses/{business_id}/inventory", tags=["inventory"])
def list_inventory(business_id: uuid.UUID, db: Db, user: CurrentUser, branch_id: uuid.UUID | None = None):
    membership = membership_or_404(db, user, business_id)
    require_permission(membership, "inventory:read")
    query = select(BranchInventory, Product).join(Product, Product.id == BranchInventory.product_id).where(
        BranchInventory.business_id == business_id
    )
    if branch_id:
        ensure_branch_access(db, membership, branch_id)
        query = query.where(BranchInventory.branch_id == branch_id)
    else:
        allowed = scoped_branch_ids(db, membership)
        if allowed is not None:
            query = query.where(BranchInventory.branch_id.in_(allowed))
    rows = db.execute(query.order_by(Product.name)).all()
    return {"items": [{
        "branch_id": str(inventory.branch_id), "product": product_json(product),
        "quantity": str(inventory.quantity), "reorder_level": str(inventory.reorder_level),
    } for inventory, product in rows]}


@app.get("/api/v1/businesses/{business_id}/reports/access-check", tags=["reports"])
def report_access_check(business_id: uuid.UUID, db: Db, user: CurrentUser):
    membership = membership_or_404(db, user, business_id)
    require_permission(membership, "reports:read")
    return {"role": membership.role, "branch_scope": "all" if membership.role == "owner" else [str(x) for x in scoped_branch_ids(db, membership)]}


@app.get("/api/v1/dashboard/summary", tags=["dashboard"])
def dashboard_summary():
    raise HTTPException(status_code=401, detail="Authenticate and select a business before requesting business dashboard data.")


from .sales import router as sales_router
app.include_router(sales_router)
from .customers import router as customers_router
app.include_router(customers_router)
