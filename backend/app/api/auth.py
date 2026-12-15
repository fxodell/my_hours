import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Annotated
from uuid import UUID
from fastapi import APIRouter, Depends, Header, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import (
    MFA_TOKEN_MINUTES,
    TOKEN_MFA,
    TOKEN_MFA_SETUP,
    check_password_length,
    create_access_token,
    decode_access_token,
    get_password_hash,
    verify_password,
    verify_password_or_dummy,
)
from app.core.config import settings
from app.models.employee import Employee
from app.schemas.auth import (
    AdminResetPasswordRequest,
    AdminResetTwoFactorRequest,
    ChangePasswordRequest,
    RequestResetRequest,
    ResetPasswordRequest,
    Token,
    TwoFactorCodeRequest,
    TwoFactorDisableRequest,
    TwoFactorEnabledResponse,
    TwoFactorSetupResponse,
    TwoFactorStatus,
    TwoFactorVerifyRequest,
)
from app.schemas.employee import EmployeeResponse
from app.api.deps import CurrentUser, CurrentAdmin, DB, get_current_user
from app.services import two_factor

router = APIRouter(prefix="/auth", tags=["auth"])
logger = logging.getLogger(__name__)


def _requires_2fa(user: Employee) -> bool:
    """Admins and super admins must use two-factor sign-in (ADR-013); others may opt in."""
    return bool(user.is_admin or user.is_super_admin)


def _access_token(user: Employee) -> str:
    return create_access_token(
        data={
            "sub": str(user.id),
            "email": user.email,
            "company_id": str(user.company_id),
            "tv": user.token_version,
        },
        expires_delta=timedelta(minutes=settings.access_token_expire_minutes),
    )


def _mfa_token(user: Employee, typ: str) -> str:
    return create_access_token(
        data={"sub": str(user.id), "tv": user.token_version, "typ": typ},
        expires_delta=timedelta(minutes=MFA_TOKEN_MINUTES),
    )


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _raise_if_locked(user: Employee) -> None:
    if user.locked_until and _as_utc(user.locked_until) > _now():
        minutes = max(1, int((_as_utc(user.locked_until) - _now()).total_seconds() // 60) + 1)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed sign-in attempts. Try again in {minutes} minute{'s' if minutes != 1 else ''}.",
        )


async def _record_failure(db: AsyncSession, user: Employee) -> None:
    user.failed_login_count = (user.failed_login_count or 0) + 1
    if user.failed_login_count >= settings.max_failed_logins:
        user.locked_until = _now() + timedelta(minutes=settings.lockout_minutes)
        user.failed_login_count = 0
        logger.warning("Sign-in locked for employee=%s after repeated failures", user.id)
    await db.commit()


def _reset_failures(user: Employee) -> None:
    user.failed_login_count = 0
    user.locked_until = None


@router.post("/login", response_model=Token)
async def login(
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Token:
    result = await db.execute(
        select(Employee).where(Employee.email == form_data.username)
    )
    user = result.scalar_one_or_none()

    if user:
        _raise_if_locked(user)

    if not verify_password_or_dummy(form_data.password, user.password_hash if user else None):
        if user:
            await _record_failure(db, user)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive",
        )

    if user.totp_enabled:
        # Password was right; the failure count is cleared only after the second step succeeds.
        return Token(mfa_required=True, mfa_token=_mfa_token(user, TOKEN_MFA))

    _reset_failures(user)
    await db.commit()

    if _requires_2fa(user):
        return Token(mfa_setup_required=True, mfa_token=_mfa_token(user, TOKEN_MFA_SETUP))

    return Token(access_token=_access_token(user))


async def _user_from_mfa_token(db: AsyncSession, token: str, typ: str) -> Employee:
    invalid = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Sign-in step expired. Please sign in again.",
    )
    payload = decode_access_token(token)
    if not payload or payload.get("typ") != typ:
        raise invalid
    try:
        user_id = UUID(payload.get("sub", ""))
    except ValueError:
        raise invalid
    user = (await db.execute(select(Employee).where(Employee.id == user_id))).scalar_one_or_none()
    if not user or not user.is_active or payload.get("tv") != user.token_version:
        raise invalid
    return user


def _check_second_factor(user: Employee, code: str) -> bool:
    """Accept a current authenticator code or an unused backup code; updates the user on success."""
    secret = two_factor.decrypt_secret(user.totp_secret_enc) if user.totp_secret_enc else None
    if secret:
        step = two_factor.verify_code(secret, code, user.totp_last_step)
        if step is not None:
            user.totp_last_step = step
            return True
    remaining = two_factor.use_backup_code(user.totp_backup_codes, code)
    if remaining is not None:
        user.totp_backup_codes = remaining
        logger.info("Backup code used for employee=%s (%d left)", user.id, len(remaining))
        return True
    return False


@router.post("/2fa/verify", response_model=Token)
async def verify_two_factor(body: TwoFactorVerifyRequest, db: DB) -> Token:
    """Second sign-in step: exchange the short-lived mfa_token and a code for an access token."""
    user = await _user_from_mfa_token(db, body.mfa_token, TOKEN_MFA)
    _raise_if_locked(user)
    if not user.totp_enabled or not _check_second_factor(user, body.code):
        await _record_failure(db, user)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect code")
    _reset_failures(user)
    await db.commit()
    return Token(access_token=_access_token(user))


async def _user_for_2fa_setup(
    db: DB, authorization: Annotated[str | None, Header()] = None
) -> Employee:
    """2FA setup accepts a normal access token (from Profile) or the setup token from sign-in."""
    token = authorization.split(" ", 1)[1] if authorization and authorization.lower().startswith("bearer ") else ""
    payload = decode_access_token(token) if token else None
    if payload and payload.get("typ") == TOKEN_MFA_SETUP:
        return await _user_from_mfa_token(db, token, TOKEN_MFA_SETUP)
    return await get_current_user(token, db)


SetupUser = Annotated[Employee, Depends(_user_for_2fa_setup)]


@router.get("/2fa/status", response_model=TwoFactorStatus)
async def two_factor_status(current_user: CurrentUser) -> TwoFactorStatus:
    return TwoFactorStatus(
        enabled=current_user.totp_enabled,
        required=_requires_2fa(current_user),
        backup_codes_left=len(current_user.totp_backup_codes or []) if current_user.totp_enabled else 0,
    )


@router.post("/2fa/setup", response_model=TwoFactorSetupResponse)
async def start_two_factor_setup(user: SetupUser, db: DB) -> TwoFactorSetupResponse:
    """Create a new authenticator secret. It takes effect only after /2fa/enable confirms a code."""
    if user.totp_enabled:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Two-factor sign-in is already on")
    secret = two_factor.new_secret()
    user.totp_secret_enc = two_factor.encrypt_secret(secret)
    user.totp_last_step = None
    await db.commit()
    uri = two_factor.otpauth_uri(secret, user.email)
    return TwoFactorSetupResponse(secret=secret, otpauth_uri=uri, qr_svg=two_factor.qr_svg(uri))


@router.post("/2fa/enable", response_model=TwoFactorEnabledResponse)
async def enable_two_factor(
    body: TwoFactorCodeRequest, user: SetupUser, db: DB,
    authorization: Annotated[str | None, Header()] = None,
) -> TwoFactorEnabledResponse:
    """Confirm the first code from the app, turn 2FA on and return backup codes (shown once)."""
    if user.totp_enabled:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Two-factor sign-in is already on")
    secret = two_factor.decrypt_secret(user.totp_secret_enc) if user.totp_secret_enc else None
    if not secret:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Start setup first")
    step = two_factor.verify_code(secret, body.code, user.totp_last_step)
    if step is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Incorrect code. Check the time on your phone and try again.")
    plain, hashes = two_factor.new_backup_codes()
    user.totp_enabled = True
    user.totp_last_step = step
    user.totp_backup_codes = hashes
    await db.commit()
    logger.info("Two-factor sign-in turned on for employee=%s", user.id)
    # During sign-in (setup token), finish signing the user in.
    payload = decode_access_token((authorization or " ").split(" ", 1)[-1]) or {}
    token = _access_token(user) if payload.get("typ") == TOKEN_MFA_SETUP else None
    return TwoFactorEnabledResponse(backup_codes=plain, access_token=token)


@router.post("/2fa/backup-codes", response_model=TwoFactorEnabledResponse)
async def regenerate_backup_codes(body: TwoFactorCodeRequest, current_user: CurrentUser, db: DB) -> TwoFactorEnabledResponse:
    """Replace all backup codes. Needs a current authenticator code."""
    secret = two_factor.decrypt_secret(current_user.totp_secret_enc) if current_user.totp_secret_enc else None
    step = two_factor.verify_code(secret, body.code, current_user.totp_last_step) if (secret and current_user.totp_enabled) else None
    if step is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Incorrect code")
    plain, hashes = two_factor.new_backup_codes()
    current_user.totp_last_step = step
    current_user.totp_backup_codes = hashes
    await db.commit()
    return TwoFactorEnabledResponse(backup_codes=plain)


@router.post("/2fa/disable")
async def disable_two_factor(body: TwoFactorDisableRequest, current_user: CurrentUser, db: DB) -> dict:
    if _requires_2fa(current_user):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Admins must keep two-factor sign-in on")
    if not current_user.totp_enabled:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Two-factor sign-in is not on")
    if not verify_password(body.password, current_user.password_hash) or not _check_second_factor(current_user, body.code):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Incorrect password or code")
    _clear_two_factor(current_user)
    await db.commit()
    return {"message": "Two-factor sign-in turned off"}


def _clear_two_factor(user: Employee) -> None:
    user.totp_enabled = False
    user.totp_secret_enc = None
    user.totp_last_step = None
    user.totp_backup_codes = None


@router.get("/me", response_model=EmployeeResponse)
async def get_current_user_info(current_user: CurrentUser) -> Employee:
    return current_user


@router.post("/change-password")
async def change_password(
    current_user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
    body: ChangePasswordRequest,
) -> dict:
    if not verify_password(body.current_password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect",
        )

    check_password_length(body.new_password)

    current_user.password_hash = get_password_hash(body.new_password)
    # Sign out other devices; this device gets a fresh token.
    current_user.token_version += 1
    await db.commit()

    return {"message": "Password changed successfully", "access_token": _access_token(current_user)}


@router.post("/request-reset")
async def request_password_reset(
    body: RequestResetRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Request a password reset token. In production, this would send an email."""
    result = await db.execute(
        select(Employee).where(Employee.email == body.email)
    )
    user = result.scalar_one_or_none()

    # Always return success to prevent email enumeration
    if not user or not user.is_active:
        return {"message": "If an account with that email exists, a reset link has been sent."}

    # Generate reset token
    token = secrets.token_urlsafe(32)
    user.reset_token = token
    user.reset_token_expires = datetime.now(timezone.utc) + timedelta(hours=1)
    await db.commit()

    # In production, send email with token
    # For development, log the token
    if settings.debug:
        import logging
        logging.getLogger(__name__).debug(f"Password reset token for {body.email}: {token}")

    return {"message": "If an account with that email exists, a reset link has been sent."}


@router.post("/reset-password")
async def reset_password(
    body: ResetPasswordRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Reset password using a reset token."""
    result = await db.execute(
        select(Employee).where(Employee.reset_token == body.token)
    )
    user = result.scalar_one_or_none()

    if not user or (user.reset_token_expires and user.reset_token_expires < datetime.now(timezone.utc)):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired reset token",
        )

    check_password_length(body.new_password)

    user.password_hash = get_password_hash(body.new_password)
    user.reset_token = None
    user.reset_token_expires = None
    user.token_version += 1
    _reset_failures(user)
    await db.commit()

    return {"message": "Password has been reset successfully"}


@router.post("/admin-reset-password")
async def admin_reset_password(
    body: AdminResetPasswordRequest,
    db: DB,
    current_user: CurrentAdmin,
) -> dict:
    """Admin-only: reset another user's password without requiring their current password."""
    check_password_length(body.new_password)

    try:
        emp_uuid = UUID(body.employee_id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid employee ID",
        )

    # Scope to same company unless super-admin
    if current_user.is_super_admin:
        result = await db.execute(
            select(Employee).where(Employee.id == emp_uuid)
        )
    else:
        result = await db.execute(
            select(Employee).where(Employee.id == emp_uuid, Employee.company_id == current_user.company_id)
        )
    employee = result.scalar_one_or_none()

    if not employee:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Employee not found",
        )

    import logging
    logger = logging.getLogger(__name__)
    logger.info(
        "Admin password reset: admin=%s (company=%s) reset password for employee=%s (company=%s)",
        current_user.id, current_user.company_id, employee.id, employee.company_id,
    )

    employee.password_hash = get_password_hash(body.new_password)
    employee.reset_token = None
    employee.reset_token_expires = None
    employee.token_version += 1
    _reset_failures(employee)
    await db.commit()

    return {"message": f"Password reset successfully for {employee.first_name} {employee.last_name}"}


@router.post("/admin-reset-2fa")
async def admin_reset_two_factor(body: AdminResetTwoFactorRequest, db: DB, current_user: CurrentAdmin) -> dict:
    """Admin-only: turn off another user's 2FA (lost phone) and sign them out everywhere.
    Admins and super admins are asked to set it up again at their next sign-in."""
    try:
        emp_uuid = UUID(body.employee_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid employee ID")
    if emp_uuid == current_user.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Ask another admin to reset your own two-factor sign-in")
    q = select(Employee).where(Employee.id == emp_uuid)
    if not current_user.is_super_admin:
        q = q.where(Employee.company_id == current_user.company_id)
    employee = (await db.execute(q)).scalar_one_or_none()
    if not employee:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found")
    _clear_two_factor(employee)
    employee.token_version += 1
    _reset_failures(employee)
    await db.commit()
    logger.info("Admin 2FA reset: admin=%s reset two-factor sign-in for employee=%s", current_user.id, employee.id)
    return {"message": f"Two-factor sign-in reset for {employee.first_name} {employee.last_name}"}
