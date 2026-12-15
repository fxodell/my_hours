from typing import Optional
from uuid import UUID
from pydantic import BaseModel


class Token(BaseModel):
    """Sign-in result. Either access_token is set, or mfa_token with one of the two flags:
    mfa_required (enter a code from the authenticator app) or mfa_setup_required (admins must set up 2FA)."""
    access_token: Optional[str] = None
    token_type: str = "bearer"
    mfa_required: bool = False
    mfa_setup_required: bool = False
    mfa_token: Optional[str] = None


class TwoFactorVerifyRequest(BaseModel):
    mfa_token: str
    code: str  # 6-digit app code or a backup code


class TwoFactorCodeRequest(BaseModel):
    code: str


class TwoFactorDisableRequest(BaseModel):
    password: str
    code: str


class TwoFactorSetupResponse(BaseModel):
    secret: str
    otpauth_uri: str
    qr_svg: str


class TwoFactorEnabledResponse(BaseModel):
    backup_codes: list[str]
    access_token: Optional[str] = None  # set when 2FA was set up during sign-in
    token_type: str = "bearer"


class TwoFactorStatus(BaseModel):
    enabled: bool
    required: bool
    backup_codes_left: int


class AdminResetTwoFactorRequest(BaseModel):
    employee_id: str


class TokenData(BaseModel):
    user_id: Optional[UUID] = None
    email: Optional[str] = None


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


class RequestResetRequest(BaseModel):
    email: str


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str


class AdminResetPasswordRequest(BaseModel):
    employee_id: str
    new_password: str
