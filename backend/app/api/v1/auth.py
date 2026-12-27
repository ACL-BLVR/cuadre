import re

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import (
    AuthContext,
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from app.models.entities import Organization, User, UserRole
from app.schemas.auth import AuthTokenResponse, LoginRequest, RegisterRequest, UserProfileResponse
from app.services.audit import record_audit

router = APIRouter(prefix="/auth", tags=["auth"])


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug[:60] or "workspace"


def _set_session_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        key=settings.cookie_name,
        value=token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.access_token_expire_minutes * 60,
        path="/",
    )


def _to_profile(user: User, org: Organization) -> UserProfileResponse:
    settings = get_settings()
    return UserProfileResponse(
        id=user.id,
        org_id=org.id,
        org_name=org.name,
        org_base_currency=org.base_currency,
        is_demo_org=org.is_demo,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        ai_extraction_enabled=settings.ai_extraction_enabled,
        created_at=user.created_at,
    )


@router.post("/register", response_model=AuthTokenResponse, status_code=status.HTTP_201_CREATED)
async def register(
    body: RegisterRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> AuthTokenResponse:
    email = body.email.lower().strip()
    existing = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email is already registered.")

    base_slug = _slugify(body.organization_name)
    slug = base_slug
    suffix = 1
    while (await db.execute(select(Organization).where(Organization.slug == slug))).scalar_one_or_none():
        suffix += 1
        slug = f"{base_slug}-{suffix}"

    org = Organization(
        name=body.organization_name.strip(),
        slug=slug,
        base_currency=body.base_currency.upper(),
        is_demo=False,
    )
    db.add(org)
    await db.flush()

    user = User(
        org_id=org.id,
        email=email,
        full_name=body.full_name.strip(),
        password_hash=hash_password(body.password),
        role=UserRole.OWNER,
    )
    db.add(user)
    await db.flush()

    await record_audit(
        db,
        org_id=org.id,
        actor=AuthContext(user.id, org.id, user.email, user.role),
        entity_type="organization",
        entity_id=org.id,
        action="WORKSPACE_CREATED",
        after_state={"name": org.name, "base_currency": org.base_currency},
    )
    await db.commit()

    token = create_access_token(user_id=user.id, org_id=org.id, email=user.email, role=user.role)
    _set_session_cookie(response, token)
    return AuthTokenResponse(access_token=token, user=_to_profile(user, org))


@router.post("/login", response_model=AuthTokenResponse)
async def login(
    body: LoginRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> AuthTokenResponse:
    email = body.email.lower().strip()
    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user is None or not user.is_active or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password.")

    org = await db.get(Organization, user.org_id)
    if org is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Organization not found.")

    token = create_access_token(user_id=user.id, org_id=org.id, email=user.email, role=user.role)
    _set_session_cookie(response, token)
    return AuthTokenResponse(access_token=token, user=_to_profile(user, org))


@router.post("/demo-login", response_model=AuthTokenResponse)
async def demo_login(
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> AuthTokenResponse:
    settings = get_settings()
    if not settings.demo_workspace_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Demo login is disabled.")

    user = (
        await db.execute(select(User).where(User.email == settings.demo_user_email.lower()))
    ).scalar_one_or_none()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Demo workspace has not been seeded yet. Run: python -m scripts.seed_demo",
        )
    org = await db.get(Organization, user.org_id)
    if org is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Demo org missing.")

    token = create_access_token(user_id=user.id, org_id=org.id, email=user.email, role=user.role)
    _set_session_cookie(response, token)
    return AuthTokenResponse(access_token=token, user=_to_profile(user, org))


@router.post("/logout")
async def logout(response: Response) -> dict[str, str]:
    settings = get_settings()
    response.delete_cookie(key=settings.cookie_name, path="/")
    return {"status": "logged_out"}


@router.get("/me", response_model=UserProfileResponse)
async def me(
    ctx: AuthContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> UserProfileResponse:
    user = await db.get(User, ctx.user_id)
    org = await db.get(Organization, ctx.org_id)
    if user is None or org is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session user not found.")
    return _to_profile(user, org)
