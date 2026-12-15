import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import Cookie, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from sqlalchemy import select, or_, func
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
from .models import AuditLog, AuthSession, Branch, BranchInventory, Business, BusinessMembership, MemberInvitation, PlatformAdmin, Product, User, UserBranchAccess, SubscriptionPlan, BusinessSubscription, SubscriptionPayment
from .schemas import (
    AcceptInvitationRequest, BranchCreate, BusinessCreate, InventoryUpsert, LoginRequest,
    MasterBusinessCreate, MasterInvitationCreate, MemberBranchesUpdate, MemberInviteCreate, MemberStatusUpdate, PlatformAdminCreate, PlatformAdminStatusUpdate, ProductCreate, ProductUpdate, RegisterRequest, SubscriptionPlanCreate, BusinessSubscriptionAssign,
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
        "description": product.description, "image_url": product.image_url, "unit_price": str(product.unit_price),
        "tax_rate": str(product.tax_rate), "active": product.active,
        "created_at": product.created_at.isoformat() if product.created_at else None,
        "updated_at": product.updated_at.isoformat() if product.updated_at else None,
    }


@app.get("/health", tags=["system"])
def health():
    return {"status": "ok", "service": settings.app_name, "environment": settings.app_env}


@app.post("/api/v1/auth/register", status_code=403, tags=["authentication"])
def register_disabled():
    raise HTTPException(status_code=403, detail="Public business registration is disabled. Contact the Master Admin.")


@app.post("/api/v1/auth/login", tags=["authentication"])
@limiter.limit("5/minute")
def login(request: Request, payload: LoginRequest, db: Db, response: Response):
    user = db.scalar(select(User).where(User.email == payload.email.lower()))
    stored_hash = user.password_hash if user else DUMMY_PASSWORD_HASH
    password_ok = verify_password(payload.password, stored_hash)
    if user is None or not password_ok or user.status != "active":
        raise HTTPException(status_code=401, detail="Email or password is incorrect.")

    # Master Admin accounts are explicitly provisioned and stored separately.
    is_platform_admin = db.scalar(select(PlatformAdmin.user_id).where(
        PlatformAdmin.user_id == user.id, PlatformAdmin.active.is_(True)
    )) is not None
    owner_membership = db.scalar(select(BusinessMembership.id).where(
        BusinessMembership.user_id == user.id,
        BusinessMembership.role.in_({"owner", "admin"}),
        BusinessMembership.status == "active",
    ))
    owner_access = is_platform_admin or owner_membership is not None
    scoped_business_id = None
    scoped_branch_id = None

    if not owner_access:
        memberships = db.scalars(select(BusinessMembership).where(
            BusinessMembership.user_id == user.id,
            BusinessMembership.status == "active",
        )).all()
        assigned = []
        for membership in memberships:
            rows = db.execute(
                select(UserBranchAccess.business_id, UserBranchAccess.branch_id)
                .join(Branch, Branch.id == UserBranchAccess.branch_id)
                .where(
                    UserBranchAccess.business_id == membership.business_id,
                    UserBranchAccess.membership_id == membership.id,
                    Branch.status == "active",
                )
            ).all()
            assigned.extend((business_id, branch_id) for business_id, branch_id in rows)

        # Do not guess when an account has access to more than one store.
        if len(assigned) != 1:
            raise HTTPException(
                status_code=403,
                detail="This account must have exactly one active store assignment for direct sign-in. Contact the Master Admin.",
            )
        scoped_business_id, scoped_branch_id = assigned[0]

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
    platform_admin = db.get(PlatformAdmin, user.id)
    if platform_admin is not None and platform_admin.active:
        return {
            "user": {"id": str(user.id), "email": user.email, "full_name": user.full_name},
            "businesses": [],
            "access_mode": "platform_admin",
            "platform_admin_role": platform_admin.role,
            "active_branch_id": None,
        }
    query = select(BusinessMembership, Business).join(Business, Business.id == BusinessMembership.business_id).where(
        BusinessMembership.user_id == user.id,
        BusinessMembership.status == "active",
        Business.archived_at.is_(None),
    )

    owner_access = getattr(user, "auth_owner_access", None)
    scoped_business_id = getattr(user, "auth_scope_business_id", None)
    scoped_branch_id = getattr(user, "auth_scope_branch_id", None)
    if owner_access is True:
        query = query.where(BusinessMembership.role.in_({"owner", "admin"}))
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



def require_platform_admin(db: Session, user: User) -> None:
    admin = db.get(PlatformAdmin, user.id)
    if admin is None or not admin.active:
        raise HTTPException(status_code=403, detail="Platform Master access is required.")


def require_super_platform_admin(db: Session, user: User) -> None:
    admin = db.get(PlatformAdmin, user.id)
    if admin is None or not admin.active or admin.role != "super_admin":
        raise HTTPException(status_code=403, detail="Super Platform Master access is required.")




def subscription_plan_json(plan: SubscriptionPlan) -> dict:
    return {
        "id": str(plan.id), "code": plan.code, "name": plan.name,
        "description": plan.description, "price_amount": str(plan.price_amount),
        "currency": plan.currency, "billing_interval": plan.billing_interval,
        "trial_days": plan.trial_days, "grace_days": plan.grace_days,
        "limits": plan.limits_json or {}, "features": plan.features_json or {},
        "active": plan.active,
    }


def subscription_json(db: Session, subscription: BusinessSubscription) -> dict:
    plan = db.get(SubscriptionPlan, subscription.plan_id)
    now = datetime.now(timezone.utc)
    end = subscription.current_period_end
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    days_left = max(0, (end - now).days)
    effective_status = subscription.status
    if effective_status in {"active", "trialing", "past_due"} and end <= now:
        grace = subscription.grace_ends_at
        if grace is not None and grace.tzinfo is None:
            grace = grace.replace(tzinfo=timezone.utc)
        effective_status = "past_due" if grace and grace > now else "expired"
    return {
        "id": str(subscription.id), "business_id": str(subscription.business_id),
        "plan": subscription_plan_json(plan) if plan else None,
        "status": effective_status, "starts_at": subscription.starts_at.isoformat(),
        "current_period_start": subscription.current_period_start.isoformat(),
        "current_period_end": subscription.current_period_end.isoformat(),
        "grace_ends_at": subscription.grace_ends_at.isoformat() if subscription.grace_ends_at else None,
        "days_remaining": days_left, "auto_renew": subscription.auto_renew,
    }


@app.get("/api/v1/master/subscription-plans", tags=["subscriptions"])
def master_list_subscription_plans(db: Db, user: CurrentUser):
    require_platform_admin(db, user)
    plans = db.scalars(select(SubscriptionPlan).order_by(SubscriptionPlan.price_amount)).all()
    return {"items": [subscription_plan_json(p) for p in plans]}


@app.post("/api/v1/master/subscription-plans", status_code=201, tags=["subscriptions"])
def master_create_subscription_plan(payload: SubscriptionPlanCreate, db: Db, user: CurrentUser):
    require_platform_admin(db, user)
    plan = SubscriptionPlan(
        code=payload.code.upper(), name=payload.name, description=payload.description,
        price_amount=payload.price_amount, billing_interval=payload.billing_interval,
        trial_days=payload.trial_days, grace_days=payload.grace_days,
        limits_json=payload.limits, features_json=payload.features, active=True,
    )
    db.add(plan)
    commit_or_conflict(db)
    return subscription_plan_json(plan)


@app.get("/api/v1/master/subscriptions", tags=["subscriptions"])
def master_list_subscriptions(db: Db, user: CurrentUser):
    require_platform_admin(db, user)
    rows = db.scalars(select(BusinessSubscription).order_by(BusinessSubscription.current_period_end)).all()
    items = []
    for row in rows:
        business = db.get(Business, row.business_id)
        item = subscription_json(db, row)
        item["business_name"] = business.name if business else "Unknown"
        items.append(item)
    return {"items": items}


@app.put("/api/v1/master/businesses/{business_id}/subscription", tags=["subscriptions"])
def master_assign_subscription(business_id: uuid.UUID, payload: BusinessSubscriptionAssign, db: Db, user: CurrentUser):
    require_platform_admin(db, user)
    business = db.get(Business, business_id)
    plan = db.get(SubscriptionPlan, payload.plan_id)
    if business is None or business.archived_at is not None:
        raise HTTPException(status_code=404, detail="Business not found.")
    if plan is None or not plan.active:
        raise HTTPException(status_code=404, detail="Active subscription plan not found.")
    now = payload.starts_at or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    if plan.billing_interval == "yearly":
        end = now + timedelta(days=365)
    elif plan.billing_interval == "quarterly":
        end = now + timedelta(days=90)
    else:
        end = now + timedelta(days=30)
    grace_end = end + timedelta(days=plan.grace_days)
    current = db.scalar(select(BusinessSubscription).where(
        BusinessSubscription.business_id == business_id,
        BusinessSubscription.status.in_({"active", "trialing", "past_due"}),
    ).order_by(BusinessSubscription.created_at.desc()))
    if current is None:
        current = BusinessSubscription(
            business_id=business_id, plan_id=plan.id, status="trialing" if plan.trial_days else "active",
            starts_at=now, current_period_start=now,
            current_period_end=now + timedelta(days=plan.trial_days) if plan.trial_days else end,
            grace_ends_at=(now + timedelta(days=plan.trial_days + plan.grace_days)) if plan.trial_days else grace_end,
            auto_renew=payload.auto_renew,
        )
        db.add(current)
    else:
        current.plan_id = plan.id
        current.status = "trialing" if plan.trial_days else "active"
        current.starts_at = now
        current.current_period_start = now
        current.current_period_end = now + timedelta(days=plan.trial_days) if plan.trial_days else end
        current.grace_ends_at = now + timedelta(days=plan.trial_days + plan.grace_days) if plan.trial_days else grace_end
        current.auto_renew = payload.auto_renew
    audit(db, business_id, user.id, "subscription.assigned", "subscription", current.id)
    commit_or_conflict(db)
    return subscription_json(db, current)


@app.get("/api/v1/businesses/{business_id}/subscription", tags=["subscriptions"])
def business_get_subscription(business_id: uuid.UUID, db: Db, user: CurrentUser):
    membership = membership_or_404(db, user, business_id)
    require_permission(membership, "business:read")
    current = db.scalar(select(BusinessSubscription).where(
        BusinessSubscription.business_id == business_id,
        BusinessSubscription.status.in_({"active", "trialing", "past_due"}),
    ).order_by(BusinessSubscription.created_at.desc()))
    if current is None:
        return {"subscription": None}
    return {"subscription": subscription_json(db, current)}

@app.get("/api/v1/master/overview", tags=["master-admin"])
def master_overview(db: Db, user: CurrentUser):
    require_platform_admin(db, user)
    return {
        "businesses": db.scalar(select(func.count()).select_from(Business).where(Business.archived_at.is_(None))) or 0,
        "branches": db.scalar(select(func.count()).select_from(Branch).where(Branch.status == "active")) or 0,
        "users": db.scalar(select(func.count()).select_from(User)) or 0,
        "pending_invitations": db.scalar(select(func.count()).select_from(MemberInvitation).where(
            MemberInvitation.accepted_at.is_(None), MemberInvitation.expires_at > datetime.now(timezone.utc)
        )) or 0,
    }


@app.get("/api/v1/master/businesses", tags=["master-admin"])
def master_list_businesses(db: Db, user: CurrentUser):
    require_platform_admin(db, user)
    businesses = db.scalars(select(Business).order_by(Business.created_at.desc())).all()
    items = []
    for business in businesses:
        branch_count = db.scalar(select(func.count()).select_from(Branch).where(
            Branch.business_id == business.id, Branch.status == "active"
        )) or 0
        member_count = db.scalar(select(func.count()).select_from(BusinessMembership).where(
            BusinessMembership.business_id == business.id, BusinessMembership.status == "active"
        )) or 0
        items.append({
            "id": str(business.id), "name": business.name,
            "operating_mode": business.operating_mode,
            "status": "archived" if business.archived_at else "active",
            "branch_count": branch_count, "user_count": member_count,
            "created_at": business.created_at.isoformat() if business.created_at else None,
        })
    return {"items": items}


@app.post("/api/v1/master/businesses", status_code=201, tags=["master-admin"])
def master_create_business(payload: MasterBusinessCreate, db: Db, user: CurrentUser):
    require_platform_admin(db, user)
    business = Business(name=payload.business_name, operating_mode="single_store")
    db.add(business)
    db.flush()
    branch = Branch(
        business_id=business.id, code="MAIN", name=payload.first_branch_name,
        status="active", address={},
    )
    db.add(branch)
    db.flush()
    audit(db, business.id, user.id, "master.business_created", "business", business.id)
    commit_or_conflict(db)
    return {
        "id": str(business.id), "name": business.name,
        "operating_mode": business.operating_mode,
        "first_branch": {"id": str(branch.id), "name": branch.name, "code": branch.code},
    }


@app.get("/api/v1/master/businesses/{business_id}/branches", tags=["master-admin"])
def master_list_branches(business_id: uuid.UUID, db: Db, user: CurrentUser):
    require_platform_admin(db, user)
    business = db.get(Business, business_id)
    if business is None:
        raise HTTPException(status_code=404, detail="Business not found.")
    branches = db.scalars(select(Branch).where(
        Branch.business_id == business_id, Branch.status != "archived"
    ).order_by(Branch.name)).all()
    return {"items": [{"id": str(b.id), "name": b.name, "code": b.code, "status": b.status} for b in branches]}


@app.post("/api/v1/master/businesses/{business_id}/branches", status_code=201, tags=["master-admin"])
def master_create_branch(business_id: uuid.UUID, payload: BranchCreate, db: Db, user: CurrentUser):
    require_platform_admin(db, user)
    business = db.get(Business, business_id)
    if business is None or business.archived_at is not None:
        raise HTTPException(status_code=404, detail="Business not found.")
    branch = Branch(business_id=business_id, name=payload.name, code=payload.code, status="active")
    db.add(branch)
    db.flush()
    count = db.scalar(select(func.count()).select_from(Branch).where(
        Branch.business_id == business_id, Branch.status == "active"
    )) or 0
    business.operating_mode = "multi_branch" if count > 1 else "single_store"
    audit(db, business_id, user.id, "master.branch_created", "branch", branch.id, branch.id)
    commit_or_conflict(db)
    return {"id": str(branch.id), "name": branch.name, "code": branch.code, "operating_mode": business.operating_mode}


@app.post("/api/v1/master/businesses/{business_id}/invitations", status_code=201, tags=["master-admin"])
def master_create_invitation(business_id: uuid.UUID, payload: MasterInvitationCreate, db: Db, user: CurrentUser):
    require_platform_admin(db, user)
    business = db.get(Business, business_id)
    if business is None or business.archived_at is not None:
        raise HTTPException(status_code=404, detail="Business not found.")
    if payload.role in {"owner", "admin"} and payload.branch_ids:
        raise HTTPException(status_code=422, detail="Business Admin and Owner accounts have access to all branches; leave branch selection empty.")
    if payload.role not in {"owner", "admin"} and len(payload.branch_ids) != 1:
        raise HTTPException(status_code=422, detail="Select exactly one branch for a store-level account.")
    if len(set(payload.branch_ids)) != len(payload.branch_ids):
        raise HTTPException(status_code=422, detail="Duplicate branch IDs are not allowed.")
    if payload.role in {"owner", "admin"} and payload.reports_to_membership_id is not None:
        raise HTTPException(status_code=422, detail="Business-wide roles cannot report to a branch-level user.")
    if payload.reports_to_membership_id is not None:
        parent = db.scalar(select(BusinessMembership).where(
            BusinessMembership.id == payload.reports_to_membership_id,
            BusinessMembership.business_id == business_id,
            BusinessMembership.status == "active",
        ))
        if parent is None:
            raise HTTPException(status_code=422, detail="Select an active reporting manager from this business.")
    branches = db.scalars(select(Branch).where(
        Branch.business_id == business_id, Branch.id.in_(payload.branch_ids), Branch.status == "active"
    )).all() if payload.branch_ids else []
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
        MemberInvitation.business_id == business_id, MemberInvitation.email == email,
        MemberInvitation.accepted_at.is_(None),
    )).all()
    for item in pending:
        item.expires_at = now
    raw_token = secrets.token_urlsafe(40)
    invitation = MemberInvitation(
        business_id=business_id, email=email, role=payload.role,
        token_hash=hashlib.sha256(raw_token.encode("utf-8")).hexdigest(),
        branch_ids=[str(branch.id) for branch in branches],
        reports_to_membership_id=payload.reports_to_membership_id,
        invited_by=user.id, expires_at=now + timedelta(hours=48),
    )
    db.add(invitation)
    db.flush()
    audit(db, business_id, user.id, "master.user_invited", "invitation", invitation.id, metadata={"role": payload.role, "email": email})
    commit_or_conflict(db)
    return {
        "invitation_id": str(invitation.id), "email": email, "role": payload.role,
        "branch_ids": [str(branch.id) for branch in branches],
        "expires_at": invitation.expires_at.isoformat(),
        "one_time_invitation_token": raw_token,
        "delivery_note": "Copy and share this token privately. It is displayed only once.",
    }


@app.get("/api/v1/master/businesses/{business_id}/members", tags=["master-admin"])
def master_list_members(business_id: uuid.UUID, db: Db, user: CurrentUser):
    require_platform_admin(db, user)
    business = db.get(Business, business_id)
    if business is None:
        raise HTTPException(status_code=404, detail="Business not found.")
    rows = db.execute(select(BusinessMembership, User).join(
        User, User.id == BusinessMembership.user_id
    ).where(BusinessMembership.business_id == business_id).order_by(User.full_name)).all()
    return {"items": [{
        "membership_id": str(m.id), "user_id": str(u.id), "name": u.full_name,
        "email": u.email, "mobile": u.mobile, "role": m.role,
        "status": m.status, "account_status": u.status,
        "reports_to_membership_id": str(m.reports_to_membership_id) if m.reports_to_membership_id else None,
    } for m, u in rows]}


@app.patch("/api/v1/master/users/{user_id}/status", tags=["master-admin"])
def master_update_user_status(user_id: uuid.UUID, payload: MemberStatusUpdate, db: Db, user: CurrentUser):
    require_platform_admin(db, user)
    target = db.get(User, user_id)
    if target is None or db.get(PlatformAdmin, user_id) is not None:
        raise HTTPException(status_code=404, detail="User not found.")
    target.status = "active" if payload.active else "disabled"
    target.token_version += 1
    now = datetime.now(timezone.utc)
    db.query(AuthSession).filter(AuthSession.user_id == target.id, AuthSession.revoked_at.is_(None)).update(
        {AuthSession.revoked_at: now}, synchronize_session=False
    )
    db.commit()
    return {"user_id": str(target.id), "status": target.status}


@app.post("/api/v1/businesses", status_code=403, tags=["businesses"])
def create_business_disabled():
    raise HTTPException(status_code=403, detail="Only the Master Admin can create businesses.")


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
def business_create_member_invitation(business_id: uuid.UUID, payload: MemberInviteCreate, db: Db, user: CurrentUser):
    inviter = membership_or_404(db, user, business_id)
    if inviter.role in {"owner", "admin"}:
        require_permission(inviter, "members:write")
    if inviter.role not in {"owner", "admin", "manager"}:
        raise HTTPException(status_code=403, detail="Only a Business Owner or assigned Branch Manager can invite team members.")

    # Owners and business admins may add branch managers and store staff.
    # A branch manager may add only cashiers/staff to their own assigned branch.
    if inviter.role == "manager":
        if payload.role not in {"cashier", "staff"}:
            raise HTTPException(status_code=403, detail="Branch Managers can invite only Cashiers and Staff.")
        allowed_branches = scoped_branch_ids(db, inviter) or []
        if len(payload.branch_ids) != 1 or payload.branch_ids[0] not in allowed_branches:
            raise HTTPException(status_code=403, detail="You can invite staff only to your assigned branch.")
        reports_to_id = inviter.id
    else:
        if payload.role not in {"manager", "cashier", "staff"}:
            raise HTTPException(status_code=422, detail="Select Manager, Cashier or Staff.")
        if len(payload.branch_ids) != 1:
            raise HTTPException(status_code=422, detail="Select exactly one branch for this team member.")
        reports_to_id = payload.reports_to_membership_id or inviter.id
        parent = db.scalar(select(BusinessMembership).where(
            BusinessMembership.id == reports_to_id,
            BusinessMembership.business_id == business_id,
            BusinessMembership.status == "active",
        ))
        if parent is None or parent.role not in {"owner", "admin", "manager"}:
            raise HTTPException(status_code=422, detail="Select an active Owner, Admin or Manager as reporting manager.")
        if payload.role == "manager" and parent.role not in {"owner", "admin"}:
            raise HTTPException(status_code=422, detail="A Branch Manager must report to the Business Owner or Admin.")
        if payload.role in {"cashier", "staff"} and parent.role not in {"owner", "admin", "manager"}:
            raise HTTPException(status_code=422, detail="Select a valid reporting manager.")

    if len(set(payload.branch_ids)) != len(payload.branch_ids):
        raise HTTPException(status_code=422, detail="Duplicate branch IDs are not allowed.")
    branches = db.scalars(select(Branch).where(
        Branch.business_id == business_id,
        Branch.id.in_(payload.branch_ids),
        Branch.status == "active",
    )).all()
    if len(branches) != 1:
        raise HTTPException(status_code=422, detail="Select one active branch belonging to this business.")

    email = str(payload.email).strip().lower()
    existing_user = db.scalar(select(User).where(User.email == email))
    if existing_user and db.scalar(select(BusinessMembership.id).where(
        BusinessMembership.business_id == business_id,
        BusinessMembership.user_id == existing_user.id,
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
        business_id=business_id,
        email=email,
        role=payload.role,
        token_hash=hashlib.sha256(raw_token.encode("utf-8")).hexdigest(),
        branch_ids=[str(branches[0].id)],
        reports_to_membership_id=reports_to_id,
        invited_by=user.id,
        expires_at=now + timedelta(hours=48),
    )
    db.add(invitation)
    db.flush()
    audit(db, business_id, user.id, "member.invited", "invitation", invitation.id, branches[0].id,
          metadata={"role": payload.role, "email": email, "reports_to_membership_id": str(reports_to_id)})
    commit_or_conflict(db)
    return {
        "invitation_id": str(invitation.id),
        "email": email,
        "role": payload.role,
        "branch_ids": [str(branches[0].id)],
        "reports_to_membership_id": str(reports_to_id),
        "expires_at": invitation.expires_at.isoformat(),
        "one_time_invitation_token": raw_token,
        "delivery_note": "Copy and share this token privately. It is displayed only once.",
    }


@app.get("/api/v1/businesses/{business_id}/members", tags=["members"])
def business_list_members(business_id: uuid.UUID, db: Db, user: CurrentUser):
    viewer = membership_or_404(db, user, business_id)
    if viewer.role not in {"owner", "admin", "manager"}:
        raise HTTPException(status_code=403, detail="Team directory access is not permitted.")
    query = select(BusinessMembership, User).join(
        User, User.id == BusinessMembership.user_id
    ).where(
        BusinessMembership.business_id == business_id,
        BusinessMembership.status != "revoked",
    )
    if viewer.role == "manager":
        query = query.where(BusinessMembership.reports_to_membership_id == viewer.id)
    rows = db.execute(query.order_by(User.full_name)).all()
    items = []
    for member, account in rows:
        branch_ids = list(db.scalars(select(UserBranchAccess.branch_id).where(
            UserBranchAccess.business_id == business_id,
            UserBranchAccess.membership_id == member.id,
        )).all())
        items.append({
            "membership_id": str(member.id),
            "user_id": str(account.id),
            "name": account.full_name,
            "email": account.email,
            "role": member.role,
            "status": member.status,
            "account_status": account.status,
            "reports_to_membership_id": str(member.reports_to_membership_id) if member.reports_to_membership_id else None,
            "branch_ids": [str(branch_id) for branch_id in branch_ids],
        })
    return {"items": items}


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
    if invitation.reports_to_membership_id is not None:
        parent = db.scalar(select(BusinessMembership).where(
            BusinessMembership.id == invitation.reports_to_membership_id,
            BusinessMembership.business_id == invitation.business_id,
            BusinessMembership.status == "active",
        ))
        if parent is None:
            raise HTTPException(status_code=400, detail="Invitation is invalid or expired.")
        if invitation.role == "manager" and parent.role not in {"owner", "admin"}:
            raise HTTPException(status_code=400, detail="Invitation is invalid or expired.")
        if invitation.role in {"cashier", "staff"} and parent.role not in {"owner", "admin", "manager"}:
            raise HTTPException(status_code=400, detail="Invitation is invalid or expired.")
        if parent.role == "manager":
            assigned = db.scalar(select(UserBranchAccess.branch_id).where(
                UserBranchAccess.business_id == invitation.business_id,
                UserBranchAccess.membership_id == parent.id,
                UserBranchAccess.branch_id.in_([uuid.UUID(value) for value in invitation.branch_ids]),
            ))
            if assigned is None:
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
        role=invitation.role, reports_to_membership_id=invitation.reports_to_membership_id, status="active",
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
    if invitation.role in {"owner", "admin"} and invitation.branch_ids:
        raise HTTPException(status_code=409, detail="Business-wide invitations cannot include branch restrictions.")
    if invitation.role not in {"owner", "admin"} and len(valid_branches) != 1:
        raise HTTPException(status_code=409, detail="Store staff invitations must have exactly one active branch.")
    db.add_all([
        UserBranchAccess(business_id=invitation.business_id, membership_id=membership.id, branch_id=branch.id)
        for branch in valid_branches
    ])
    invitation.accepted_at = now
    audit(db, invitation.business_id, invited_user.id, "member.invitation_accepted", "membership", membership.id)
    commit_or_conflict(db)
    business_wide_access = invitation.role in {"owner", "admin"}
    first_assigned_branch = valid_branches[0] if valid_branches else None
    session_payload = issue_auth_session(
        db, response, invited_user,
        owner_access=business_wide_access,
        business_id=None if business_wide_access else invitation.business_id,
        branch_id=None if business_wide_access else first_assigned_branch.id,
    )
    return {
        **session_payload,
        "user": {"id": str(invited_user.id), "email": invited_user.email, "full_name": invited_user.full_name},
        "business": {"id": str(business.id), "name": business.name},
        "role": membership.role, "branch_ids": [str(branch.id) for branch in valid_branches],
        "access_mode": "business_all_branches" if business_wide_access else "single_branch",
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
    if member.role in {"owner", "admin"}:
        raise HTTPException(status_code=403, detail="Owner access cannot be changed through this endpoint.")
    member.status = "active" if payload.active else "revoked"
    audit(db, business_id, user.id, "member.status_changed", "membership", member.id, metadata={"status": member.status})
    commit_or_conflict(db)
    return {"membership_id": str(member.id), "status": member.status}


@app.patch("/api/v1/businesses/{business_id}/members/{membership_id}/role", tags=["members"])
def update_member_role(business_id: uuid.UUID, membership_id: uuid.UUID, payload: MemberRoleUpdate, db: Db, user: CurrentUser):
    owner = membership_or_404(db, user, business_id)
    if owner.role not in {"owner", "admin"}:
        raise HTTPException(status_code=403, detail="Only the Business Owner or Admin can change team roles.")
    require_permission(owner, "members:write")
    member = db.scalar(select(BusinessMembership).where(
        BusinessMembership.business_id == business_id, BusinessMembership.id == membership_id
    ))
    if member is None or member.role in {"owner", "admin"}:
        raise HTTPException(status_code=404, detail="Team member not found.")
    parent = db.scalar(select(BusinessMembership).where(
        BusinessMembership.business_id == business_id,
        BusinessMembership.id == payload.reports_to_membership_id,
        BusinessMembership.status == "active",
    ))
    if parent is None or parent.role not in {"owner", "admin", "manager"}:
        raise HTTPException(status_code=422, detail="Choose an active Owner, Admin or Manager as reporting manager.")
    if payload.role == "manager" and parent.role not in {"owner", "admin"}:
        raise HTTPException(status_code=422, detail="A Branch Manager must report to the Business Owner or Admin.")
    member.role = payload.role
    member.reports_to_membership_id = parent.id
    audit(db, business_id, user.id, "member.role_changed", "membership", member.id,
          metadata={"role": member.role, "reports_to_membership_id": str(parent.id)})
    commit_or_conflict(db)
    return {"membership_id": str(member.id), "role": member.role,
            "reports_to_membership_id": str(parent.id)}


@app.get("/api/v1/businesses/{business_id}/members/invitations", tags=["members"])
def business_list_pending_invitations(business_id: uuid.UUID, db: Db, user: CurrentUser):
    viewer = membership_or_404(db, user, business_id)
    if viewer.role not in {"owner", "admin", "manager"}:
        raise HTTPException(status_code=403, detail="Team invitation access is not permitted.")
    now = datetime.now(timezone.utc)
    query = select(MemberInvitation).where(
        MemberInvitation.business_id == business_id,
        MemberInvitation.accepted_at.is_(None),
        MemberInvitation.expires_at > now,
    )
    if viewer.role == "manager":
        query = query.where(MemberInvitation.invited_by == user.id)
    rows = db.scalars(query.order_by(MemberInvitation.created_at.desc())).all()
    return {"items": [{
        "invitation_id": str(item.id), "email": item.email, "role": item.role,
        "expires_at": item.expires_at.isoformat(),
    } for item in rows]}


@app.delete("/api/v1/businesses/{business_id}/members/invitations/{invitation_id}", tags=["members"])
def business_cancel_invitation(business_id: uuid.UUID, invitation_id: uuid.UUID, db: Db, user: CurrentUser):
    viewer = membership_or_404(db, user, business_id)
    if viewer.role not in {"owner", "admin", "manager"}:
        raise HTTPException(status_code=403, detail="You cannot cancel team invitations.")
    invitation = db.scalar(select(MemberInvitation).where(
        MemberInvitation.id == invitation_id,
        MemberInvitation.business_id == business_id,
        MemberInvitation.accepted_at.is_(None),
    ))
    if invitation is None:
        raise HTTPException(status_code=404, detail="Pending invitation not found.")
    if viewer.role == "manager" and invitation.invited_by != user.id:
        raise HTTPException(status_code=403, detail="You can cancel only invitations you created.")
    invitation.expires_at = datetime.now(timezone.utc)
    audit(db, business_id, user.id, "member.invitation_cancelled", "invitation", invitation.id)
    commit_or_conflict(db)
    return {"invitation_id": str(invitation.id), "status": "cancelled"}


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
    if include_inactive and membership.role not in {"owner", "admin"}:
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
    return {"role": membership.role, "branch_scope": "all" if membership.role in {"owner", "admin"} else [str(x) for x in scoped_branch_ids(db, membership)]}


@app.get("/api/v1/dashboard/summary", tags=["dashboard"])
def dashboard_summary():
    raise HTTPException(status_code=401, detail="Authenticate and select a business before requesting business dashboard data.")


from .sales import router as sales_router
app.include_router(sales_router)
from .customers import router as customers_router
app.include_router(customers_router)


@app.get("/api/v1/master/platform-admins", tags=["master-admin"])
def master_list_platform_admins(db: Db, user: CurrentUser):
    require_super_platform_admin(db, user)
    rows = db.execute(
        select(PlatformAdmin, User).join(User, User.id == PlatformAdmin.user_id)
        .order_by(PlatformAdmin.created_at.desc())
    ).all()
    return {"items": [{
        "user_id": str(admin.user_id), "name": account.full_name,
        "email": account.email, "role": admin.role, "active": admin.active,
        "created_at": admin.created_at.isoformat() if admin.created_at else None,
    } for admin, account in rows]}


@app.post("/api/v1/master/platform-admins", status_code=201, tags=["master-admin"])
def master_create_platform_admin(payload: PlatformAdminCreate, db: Db, user: CurrentUser):
    require_super_platform_admin(db, user)
    account = db.scalar(select(User).where(User.email == payload.email.lower()))
    if account is None or account.status != "active":
        raise HTTPException(status_code=404, detail="An existing active user account with this email is required.")
    if db.get(PlatformAdmin, account.id) is not None:
        raise HTTPException(status_code=409, detail="This account is already a Platform Master.")
    db.add(PlatformAdmin(user_id=account.id, role="platform_admin", active=True, created_by_user_id=user.id))
    db.commit()
    return {"user_id": str(account.id), "email": account.email, "role": "platform_admin", "active": True}


@app.patch("/api/v1/master/platform-admins/{admin_user_id}/status", tags=["master-admin"])
def master_update_platform_admin_status(admin_user_id: uuid.UUID, payload: PlatformAdminStatusUpdate, db: Db, user: CurrentUser):
    require_super_platform_admin(db, user)
    target = db.get(PlatformAdmin, admin_user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Platform Master not found.")
    if target.role == "super_admin":
        raise HTTPException(status_code=403, detail="Super Platform Master accounts cannot be changed here.")
    if admin_user_id == user.id:
        raise HTTPException(status_code=409, detail="You cannot disable your own account.")
    target.active = payload.active
    account = db.get(User, admin_user_id)
    if account is not None:
        account.token_version += 1
        now = datetime.now(timezone.utc)
        db.query(AuthSession).filter(AuthSession.user_id == admin_user_id, AuthSession.revoked_at.is_(None)).update(
            {AuthSession.revoked_at: now}, synchronize_session=False
        )
    db.commit()
    return {"user_id": str(admin_user_id), "active": target.active}
