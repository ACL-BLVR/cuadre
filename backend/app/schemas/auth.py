from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.models.entities import UserRole


class RegisterRequest(BaseModel):
    organization_name: str = Field(min_length=2, max_length=120)
    base_currency: str = Field(default="USD", min_length=3, max_length=3)
    full_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    org_id: UUID
    org_name: str
    org_base_currency: str
    is_demo_org: bool
    email: str
    full_name: str
    role: UserRole
    ai_extraction_enabled: bool
    created_at: datetime


class AuthTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserProfileResponse
