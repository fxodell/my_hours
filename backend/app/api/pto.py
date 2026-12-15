"""Time-off balances, policy, company holidays and balance adjustments."""
from datetime import date
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import DB, CurrentAdmin, CurrentManager, CurrentUser, resolve_company_id
from app.models.employee import Employee
from app.models.pay_policy import CompanyHoliday, PayPolicy, PTOAdjustment
from app.schemas.pto import (
    AdjustmentCreate,
    AdjustmentResponse,
    HolidayCreate,
    HolidayResponse,
    PayPolicyResponse,
    PayPolicyUpdate,
)
from app.services import pto_balance
from app.services.pay_calendar import nfm_standard_holidays

router = APIRouter(prefix="/pto", tags=["pto"])


def _is_manager(user: Employee) -> bool:
    return bool(user.is_manager or user.is_admin)


async def _employee_in_scope(db: DB, current_user: Employee, employee_id: UUID | None) -> Employee:
    """The employee a request is about: yourself, or (managers) anyone in your company."""
    if employee_id is None or employee_id == current_user.id:
        return current_user
    if not _is_manager(current_user) and not current_user.is_super_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only view your own time off")
    q = select(Employee).where(Employee.id == employee_id)
    if not current_user.is_super_admin:
        q = q.where(Employee.company_id == current_user.company_id)
    emp = (await db.execute(q)).scalar_one_or_none()
    if emp is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee not found")
    return emp


# ---------------------------------------------------------------------------- balances
@router.get("/balance")
async def get_balance(
    db: DB,
    current_user: CurrentUser,
    employee_id: UUID | None = None,
    as_of: date | None = None,
) -> dict:
    emp = await _employee_in_scope(db, current_user, employee_id)
    result = await pto_balance.balance_for(db, emp, as_of or date.today())
    result["employee"] = {"id": str(emp.id), "name": emp.full_name, "email": emp.email}
    return result


@router.get("/balances")
async def list_balances(
    db: DB,
    current_user: CurrentManager,
    as_of: date | None = None,
    company_id: UUID | None = None,
) -> list[dict]:
    """One summary row per active employee in the company."""
    cid = resolve_company_id(current_user, company_id)
    day = as_of or date.today()
    policy = await pto_balance.get_policy(db, cid)
    emps = (await db.execute(
        select(Employee).where(Employee.company_id == cid).where(Employee.is_active.is_(True))
        .order_by(Employee.last_name, Employee.first_name)
    )).scalars().all()
    rows = []
    for e in emps:
        inp = await pto_balance.load_inputs(db, e, day, policy=policy, policy_loaded=True)
        b = pto_balance.compute(inp, day)
        rows.append({
            "employee_id": str(e.id), "name": e.full_name, "email": e.email, "hire_date": e.hire_date.isoformat(),
            "pay_group": e.pay_period_group, "service_years": b["service_years"], "pto_eligible": b["pto_eligible"],
            "personal": {k: b["personal"][k] for k in ("available", "pending", "used_ytd", "year_end")},
            "sick": {k: b["sick"][k] for k in ("available", "pending", "used_ytd", "year_end")},
            "holiday": {"used_hours": b["holiday"]["used_hours"], "left_days": b["holiday"]["left_days"]},
            "base_personal": b["personal"]["base"], "base_sick": b["sick"]["base"],
            "warnings": b["warnings"],
        })
    return rows


# ---------------------------------------------------------------------------- policy
def _policy_response(p: PayPolicy | None, cid: UUID) -> PayPolicyResponse:
    r = pto_balance.Rules.from_policy(p)
    return PayPolicyResponse(
        configured=p is not None, company_id=cid, week_start_day=r.week_start_day,
        cycle_anchor_end_a=r.anchor_a, cycle_anchor_end_b=r.anchor_b, payday_offset_days=r.payday_offset,
        hours_per_day=r.hours_per_day, sick_days_per_year=r.sick_days, days_by_service_year=r.days_by_service_year,
        new_hire_wait_days=r.new_hire_wait_days, min_cycle_hours=r.min_cycle_hours,
        tracking_start_date=r.tracking_start, carryover_tiers=r.carryover_tiers,
        carryover_use_days=r.carryover_use_days,
    )


@router.get("/policy", response_model=PayPolicyResponse)
async def get_policy(db: DB, current_user: CurrentUser, company_id: UUID | None = None) -> PayPolicyResponse:
    cid = resolve_company_id(current_user, company_id)
    return _policy_response(await pto_balance.get_policy(db, cid), cid)


@router.put("/policy", response_model=PayPolicyResponse)
async def put_policy(
    data: PayPolicyUpdate, db: DB, current_user: CurrentAdmin, company_id: UUID | None = None
) -> PayPolicyResponse:
    cid = resolve_company_id(current_user, company_id)
    p = await pto_balance.get_policy(db, cid)
    values = data.model_dump()
    values["carryover_tiers"] = [dict(t) for t in values["carryover_tiers"]]
    if p is None:
        p = PayPolicy(company_id=cid, **values)
        db.add(p)
    else:
        for k, v in values.items():
            setattr(p, k, v)
    await db.commit()
    await db.refresh(p)
    return _policy_response(p, cid)


# ---------------------------------------------------------------------------- holidays
@router.get("/holidays", response_model=list[HolidayResponse])
async def list_holidays(
    db: DB, current_user: CurrentUser, year: int | None = None, company_id: UUID | None = None
) -> list[CompanyHoliday]:
    cid = resolve_company_id(current_user, company_id)
    q = select(CompanyHoliday).where(CompanyHoliday.company_id == cid)
    if year:
        q = q.where(CompanyHoliday.holiday_date >= date(year, 1, 1)).where(CompanyHoliday.holiday_date <= date(year, 12, 31))
    return list((await db.execute(q.order_by(CompanyHoliday.holiday_date))).scalars().all())


@router.post("/holidays", response_model=HolidayResponse, status_code=status.HTTP_201_CREATED)
async def add_holiday(
    data: HolidayCreate, db: DB, current_user: CurrentAdmin, company_id: UUID | None = None
) -> CompanyHoliday:
    cid = resolve_company_id(current_user, company_id)
    h = CompanyHoliday(company_id=cid, holiday_date=data.holiday_date, name=data.name.strip())
    db.add(h)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "There is already a holiday on that date")
    await db.refresh(h)
    return h


@router.post("/holidays/standard", response_model=list[HolidayResponse])
async def add_standard_holidays(
    db: DB, current_user: CurrentAdmin, year: int = Query(ge=2000, le=2100), company_id: UUID | None = None
) -> list[CompanyHoliday]:
    """Add NFM's 7 standard holidays for a year (skips dates that already have a holiday)."""
    cid = resolve_company_id(current_user, company_id)
    existing = {h.holiday_date for h in (await db.execute(
        select(CompanyHoliday).where(CompanyHoliday.company_id == cid)
    )).scalars().all()}
    created = []
    for d, name in nfm_standard_holidays(year):
        if d not in existing:
            h = CompanyHoliday(company_id=cid, holiday_date=d, name=name)
            db.add(h)
            created.append(h)
    await db.commit()
    for h in created:
        await db.refresh(h)
    return created


@router.delete("/holidays/{holiday_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_holiday(holiday_id: UUID, db: DB, current_user: CurrentAdmin) -> None:
    q = select(CompanyHoliday).where(CompanyHoliday.id == holiday_id)
    if not current_user.is_super_admin:
        q = q.where(CompanyHoliday.company_id == current_user.company_id)
    h = (await db.execute(q)).scalar_one_or_none()
    if h is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Holiday not found")
    await db.delete(h)
    await db.commit()


# ---------------------------------------------------------------------------- adjustments
async def _adjustment_response(db: DB, a: PTOAdjustment) -> AdjustmentResponse:
    name = None
    if a.created_by:
        author = (await db.execute(select(Employee).where(Employee.id == a.created_by))).scalar_one_or_none()
        name = author.full_name if author else None
    r = AdjustmentResponse.model_validate(a, from_attributes=True)
    r.created_by_name = name
    return r


@router.get("/adjustments", response_model=list[AdjustmentResponse])
async def list_adjustments(db: DB, current_user: CurrentUser, employee_id: UUID | None = None) -> list[AdjustmentResponse]:
    emp = await _employee_in_scope(db, current_user, employee_id)
    rows = (await db.execute(
        select(PTOAdjustment).where(PTOAdjustment.employee_id == emp.id)
        .order_by(PTOAdjustment.effective_date.desc(), PTOAdjustment.created_at.desc())
    )).scalars().all()
    return [await _adjustment_response(db, a) for a in rows]


@router.post("/adjustments", response_model=AdjustmentResponse, status_code=status.HTTP_201_CREATED)
async def add_adjustment(data: AdjustmentCreate, db: DB, current_user: CurrentAdmin) -> AdjustmentResponse:
    emp = await _employee_in_scope(db, current_user, data.employee_id)
    if data.kind == "set" and data.hours < 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "A 'set' balance can't be negative; use 'adjust'")
    a = PTOAdjustment(
        company_id=emp.company_id, employee_id=emp.id, bucket=data.bucket, kind=data.kind,
        effective_date=data.effective_date, hours=data.hours, reason=data.reason.strip(), created_by=current_user.id,
    )
    db.add(a)
    await db.commit()
    await db.refresh(a)
    return await _adjustment_response(db, a)


@router.delete("/adjustments/{adjustment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_adjustment(adjustment_id: UUID, db: DB, current_user: CurrentAdmin) -> None:
    q = select(PTOAdjustment).where(PTOAdjustment.id == adjustment_id)
    if not current_user.is_super_admin:
        q = q.where(PTOAdjustment.company_id == current_user.company_id)
    a = (await db.execute(q)).scalar_one_or_none()
    if a is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Adjustment not found")
    await db.delete(a)
    await db.commit()
