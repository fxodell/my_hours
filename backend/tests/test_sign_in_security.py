"""Sign-in hardening (ADR-013): two-factor sign-in, lockout, sign-out-everywhere, session cap."""
from datetime import date, datetime, timedelta, timezone

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import config
from app.core.config import settings
from app.core.security import create_access_token, get_password_hash
from app.models.employee import Employee
from app.services import two_factor

PW = "adminpassword"


def _secret_from_setup(body: dict) -> str:
    return body["secret"]


async def _login(client: AsyncClient, email: str, password: str):
    return await client.post("/api/auth/login", data={"username": email, "password": password})


async def _next_code(secret: str, used_step: int | None = None) -> str:
    """A valid code that is newer than used_step (codes can't be reused)."""
    now = datetime.now(timezone.utc).timestamp()
    step = two_factor.current_step(now)
    if used_step is not None and step <= used_step:
        now += (used_step - step + 1) * two_factor.STEP_SECONDS
    return two_factor.code_for(secret, now)


@pytest_asyncio.fixture
async def admin(db_session: AsyncSession, test_company) -> Employee:
    user = Employee(
        company_id=test_company.id, email="boss@example.com", password_hash=get_password_hash(PW),
        first_name="Boss", last_name="Admin", hire_date=date(2020, 1, 1), pay_period_group="A",
        is_admin=True, is_active=True,
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


async def _enroll_admin(client: AsyncClient) -> tuple[str, list[str], str]:
    """Sign in as the admin, set up 2FA; returns (secret, backup codes, access token)."""
    r = await _login(client, "boss@example.com", PW)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["access_token"] is None and body["mfa_setup_required"] is True
    setup_hdr = {"Authorization": f"Bearer {body['mfa_token']}"}
    r = await client.post("/api/auth/2fa/setup", headers=setup_hdr)
    assert r.status_code == 200, r.text
    secret = _secret_from_setup(r.json())
    assert r.json()["qr_svg"].startswith("<svg") and r.json()["otpauth_uri"].startswith("otpauth://totp/MyHours")
    r = await client.post("/api/auth/2fa/enable", json={"code": await _next_code(secret)}, headers=setup_hdr)
    assert r.status_code == 200, r.text
    out = r.json()
    assert len(out["backup_codes"]) == 10 and out["access_token"]
    return secret, out["backup_codes"], out["access_token"]


def test_totp_matches_rfc6238_vector():
    # RFC 6238 test secret "12345678901234567890" (SHA-1); at T=59 the 8-digit code is 94287082
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    assert two_factor.code_for(secret, 59) == "287082"
    assert two_factor.verify_code(secret, "287 082", None, now=59) == 1
    assert two_factor.verify_code(secret, "287082", 1, now=59) is None  # replay refused


def test_secret_is_encrypted_at_rest():
    s = two_factor.new_secret()
    enc = two_factor.encrypt_secret(s)
    assert s not in enc and two_factor.decrypt_secret(enc) == s


@pytest.mark.asyncio
async def test_admin_must_set_up_2fa_then_needs_code(client: AsyncClient, admin):
    secret, backup, token = await _enroll_admin(client)
    assert (await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})).status_code == 200

    # next sign-in asks for a code
    r = await _login(client, "boss@example.com", PW)
    body = r.json()
    assert body["mfa_required"] is True and body["access_token"] is None
    mfa = body["mfa_token"]
    # the in-between token can't call the API
    assert (await client.get("/api/auth/me", headers={"Authorization": f"Bearer {mfa}"})).status_code == 401

    assert (await client.post("/api/auth/2fa/verify", json={"mfa_token": mfa, "code": "000000"})).status_code == 401
    # a backup code works once
    r = await client.post("/api/auth/2fa/verify", json={"mfa_token": mfa, "code": backup[0].upper()})
    assert r.status_code == 200 and r.json()["access_token"]
    assert (await client.post("/api/auth/2fa/verify", json={"mfa_token": mfa, "code": backup[0]})).status_code == 401
    hdr = {"Authorization": f"Bearer {r.json()['access_token']}"}
    status_ = (await client.get("/api/auth/2fa/status", headers=hdr)).json()
    assert status_ == {"enabled": True, "required": True, "backup_codes_left": 9}
    # admins can't turn it off
    r = await client.post("/api/auth/2fa/disable", json={"password": PW, "code": backup[1]}, headers=hdr)
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_setup_token_cannot_call_api(client: AsyncClient, admin):
    r = await _login(client, "boss@example.com", PW)
    hdr = {"Authorization": f"Bearer {r.json()['mfa_token']}"}
    assert (await client.get("/api/employees", headers=hdr)).status_code == 401


@pytest.mark.asyncio
async def test_employee_can_opt_in_and_out(client: AsyncClient, test_user, auth_headers):
    st = (await client.get("/api/auth/2fa/status", headers=auth_headers)).json()
    assert st == {"enabled": False, "required": False, "backup_codes_left": 0}
    # plain sign-in still works for employees without 2FA
    assert (await _login(client, "test@example.com", "testpassword")).json()["access_token"]

    secret = (await client.post("/api/auth/2fa/setup", headers=auth_headers)).json()["secret"]
    r = await client.post("/api/auth/2fa/enable", json={"code": await _next_code(secret)}, headers=auth_headers)
    assert r.status_code == 200 and r.json()["access_token"] is None  # already signed in
    assert (await _login(client, "test@example.com", "testpassword")).json()["mfa_required"] is True

    backup = r.json()["backup_codes"]
    r = await client.post("/api/auth/2fa/disable", json={"password": "wrong-password", "code": backup[0]}, headers=auth_headers)
    assert r.status_code == 400
    r = await client.post("/api/auth/2fa/disable", json={"password": "testpassword", "code": backup[0]}, headers=auth_headers)
    assert r.status_code == 200
    assert (await _login(client, "test@example.com", "testpassword")).json()["access_token"]


@pytest.mark.asyncio
async def test_lockout_after_repeated_failures(client: AsyncClient, test_user, db_session: AsyncSession):
    for _ in range(settings.max_failed_logins - 1):
        assert (await _login(client, "test@example.com", "nope-nope")).status_code == 401
    assert (await _login(client, "test@example.com", "nope-nope")).status_code == 401  # this one locks
    r = await _login(client, "test@example.com", "testpassword")
    assert r.status_code == 429 and "Try again in" in r.json()["detail"]

    # after the lock expires, the right password works and clears the count
    test_user.locked_until = datetime.now(timezone.utc) - timedelta(seconds=1)
    await db_session.commit()
    assert (await _login(client, "test@example.com", "testpassword")).status_code == 200


@pytest.mark.asyncio
async def test_unknown_email_is_not_locked_or_revealed(client: AsyncClient):
    for _ in range(settings.max_failed_logins + 1):
        r = await _login(client, "ghost@example.com", "whatever1")
        assert r.status_code == 401 and r.json()["detail"] == "Incorrect email or password"


@pytest.mark.asyncio
async def test_password_change_signs_out_other_sessions(client: AsyncClient, test_user, auth_headers):
    r = await client.post("/api/auth/change-password", headers=auth_headers,
                          json={"current_password": "testpassword", "new_password": "short"})
    assert r.status_code == 400  # under 8 characters
    r = await client.post("/api/auth/change-password", headers=auth_headers,
                          json={"current_password": "testpassword", "new_password": "a-longer-password"})
    assert r.status_code == 200
    assert (await client.get("/api/auth/me", headers=auth_headers)).status_code == 401  # old token
    fresh = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert (await client.get("/api/auth/me", headers=fresh)).status_code == 200


@pytest.mark.asyncio
async def test_tokens_from_before_this_change_are_rejected(client: AsyncClient, test_user):
    from jose import jwt

    old_style = jwt.encode({"sub": str(test_user.id), "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
                           settings.secret_key, algorithm=settings.algorithm)
    assert (await client.get("/api/auth/me", headers={"Authorization": f"Bearer {old_style}"})).status_code == 401


@pytest.mark.asyncio
async def test_admin_can_reset_someone_elses_2fa(client: AsyncClient, admin, test_user, auth_headers, db_session):
    secret = (await client.post("/api/auth/2fa/setup", headers=auth_headers)).json()["secret"]
    await client.post("/api/auth/2fa/enable", json={"code": await _next_code(secret)}, headers=auth_headers)
    admin_hdr = {"Authorization": f"Bearer {create_access_token({'sub': str(admin.id), 'tv': admin.token_version})}"}

    r = await client.post("/api/auth/admin-reset-2fa", json={"employee_id": str(admin.id)}, headers=admin_hdr)
    assert r.status_code == 400  # not your own
    assert (await client.post("/api/auth/admin-reset-2fa", json={"employee_id": str(test_user.id)},
                              headers=auth_headers)).status_code == 403  # employees can't
    r = await client.post("/api/auth/admin-reset-2fa", json={"employee_id": str(test_user.id)}, headers=admin_hdr)
    assert r.status_code == 200
    assert (await client.get("/api/auth/me", headers=auth_headers)).status_code == 401  # signed out
    assert (await _login(client, "test@example.com", "testpassword")).json()["access_token"]  # no code needed now


def test_session_length_is_capped_at_12_hours(monkeypatch):
    monkeypatch.setenv("ACCESS_TOKEN_EXPIRE_MINUTES", "10080")
    with pytest.warns(UserWarning):
        s = config.get_settings.__wrapped__()
    assert s.access_token_expire_minutes == 720
