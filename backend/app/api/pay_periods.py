from datetime import date, timedelta
from uuid import UUID
from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select, or_, and_
from sqlalchemy.exc import IntegrityError

from app.models.pay_period import PayPeriod
from app.schemas.pay_period import PayPeriodCreate, PayPeriodUpdate, PayPeriodResponse
from app.api.deps import DB, CurrentUser, CurrentAdmin, resolve_company_id
from app.services.pay_calendar import WEEKDAY_NAMES, plan_weekly_periods, uncovered_ranges
from app.services.pto_balance import Rules, get_policy

router = APIRouter(prefix="/pay-periods", tags=["pay-periods"])


@router.get("", response_model=list[PayPeriodResponse])
async def list_pay_periods(
    db: DB,
    current_user: CurrentUser,
    period_group: str | None = None,
    status_filter: str | None = None,
    limit: int = 20,
    company_id: UUID | None = None,
) -> list[PayPeriod]:
    cid = resolve_company_id(current_user, company_id)
    query = select(PayPeriod).where(PayPeriod.company_id == cid)

    if period_group:
        query = query.where(PayPeriod.period_group == period_group)

    if status_filter:
        query = query.where(PayPeriod.status == status_filter)

    query = query.order_by(PayPeriod.start_date.desc()).limit(limit)

    result = await db.execute(query)
    return list(result.scalars().all())


@router.get("/current", response_model=PayPeriodResponse)
async def get_current_pay_period(
    db: DB,
    current_user: CurrentUser,
) -> PayPeriod:
    """Get the current open pay period containing today's date."""
    today = date.today()

    # First try to find an open pay period that contains today's date for the employee's group
    result = await db.execute(
        select(PayPeriod)
        .where(PayPeriod.company_id == current_user.company_id)
        .where(PayPeriod.status == "open")
        .where(PayPeriod.period_group == current_user.pay_period_group)
        .where(PayPeriod.start_date <= today)
        .where(PayPeriod.end_date >= today)
        .limit(1)
    )
    pay_period = result.scalar_one_or_none()

    # Fallback: find the nearest upcoming open pay period for the employee's group
    if not pay_period:
        result = await db.execute(
            select(PayPeriod)
            .where(PayPeriod.company_id == current_user.company_id)
            .where(PayPeriod.status == "open")
            .where(PayPeriod.period_group == current_user.pay_period_group)
            .where(PayPeriod.start_date >= today)
            .order_by(PayPeriod.start_date.asc())
            .limit(1)
        )
        pay_period = result.scalar_one_or_none()

    if not pay_period:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No open pay period found",
        )

    return pay_period


GRACE_PERIOD_DAYS = 7


@router.get("/recent", response_model=list[PayPeriodResponse])
async def get_recent_pay_periods(
    db: DB,
    current_user: CurrentUser,
) -> list[PayPeriod]:
    """Get recent pay periods.

    Returns open periods within the last 45 days, plus closed periods
    still within the grace window (7 days after end_date) for late entries.
    """
    today = date.today()
    cutoff = today - timedelta(days=45)
    grace_cutoff = today - timedelta(days=GRACE_PERIOD_DAYS)

    result = await db.execute(
        select(PayPeriod)
        .where(PayPeriod.company_id == current_user.company_id)
        .where(PayPeriod.period_group == current_user.pay_period_group)
        .where(PayPeriod.start_date <= today)
        .where(PayPeriod.end_date >= cutoff)
        .where(
            or_(
                PayPeriod.status == "open",
                and_(
                    PayPeriod.status == "closed",
                    PayPeriod.end_date >= grace_cutoff,
                ),
            )
        )
        .order_by(PayPeriod.start_date.desc())
    )
    return list(result.scalars().all())


@router.get("/{pay_period_id}", response_model=PayPeriodResponse)
async def get_pay_period(
    pay_period_id: UUID,
    db: DB,
    current_user: CurrentUser,
) -> PayPeriod:
    query = select(PayPeriod).where(PayPeriod.id == pay_period_id)
    if not current_user.is_super_admin:
        query = query.where(PayPeriod.company_id == current_user.company_id)
    result = await db.execute(query)
    pay_period = result.scalar_one_or_none()

    if not pay_period:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Pay period not found",
        )

    return pay_period


@router.post("", response_model=PayPeriodResponse, status_code=status.HTTP_201_CREATED)
async def create_pay_period(
    pay_period_data: PayPeriodCreate,
    db: DB,
    current_user: CurrentAdmin,
) -> PayPeriod:
    duration = (pay_period_data.end_date - pay_period_data.start_date).days + 1
    if duration != 7:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Pay period must be exactly 7 days (end_date - start_date = 6 days)",
        )
    week_start_day = await _week_start_day(db, current_user.company_id)
    if pay_period_data.start_date.weekday() != week_start_day:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Pay period must start on a {WEEKDAY_NAMES[week_start_day]}",
        )
    if await _overlapping(db, current_user.company_id, pay_period_data.period_group,
                          pay_period_data.start_date, pay_period_data.end_date):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Pay period overlaps an existing pay period for this group",
        )

    pay_period = PayPeriod(company_id=current_user.company_id, **pay_period_data.model_dump())

    try:
        db.add(pay_period)
        await db.commit()
        await db.refresh(pay_period)
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Pay period already exists for this group and start date",
        )

    return pay_period


@router.post("/generate", response_model=list[PayPeriodResponse])
async def generate_pay_periods(
    db: DB,
    current_user: CurrentAdmin,
    start_date: date,
    weeks: int = 8,
    period_group: str = "A",
) -> list[PayPeriod]:
    """
    Generate weekly pay periods starting from start_date, which must fall on the company's week
    start day (the pay policy's week_start_day; Sunday for companies without a policy).
    If an existing period already covers part of the first week (e.g. an older Mon-Sun week), a short
    bridge period fills the gap so no day is covered twice.
    """
    week_start_day = await _week_start_day(db, current_user.company_id)
    if start_date.weekday() != week_start_day:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Start date must be a {WEEKDAY_NAMES[week_start_day]}",
        )

    if period_group not in ("A", "B"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="period_group must be 'A' or 'B'",
        )
    if weeks < 1 or weeks > 104:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="weeks must be between 1 and 104")

    created_periods = await create_weekly_periods(
        db, current_user.company_id, period_group, start_date, weeks, week_start_day
    )
    await db.commit()

    for period in created_periods:
        await db.refresh(period)

    return created_periods


async def _week_start_day(db, company_id: UUID) -> int:
    return Rules.from_policy(await get_policy(db, company_id)).week_start_day


async def _overlapping(db, company_id: UUID, group: str, start: date, end: date) -> bool:
    result = await db.execute(
        select(PayPeriod.id)
        .where(PayPeriod.company_id == company_id)
        .where(PayPeriod.period_group == group)
        .where(PayPeriod.start_date <= end)
        .where(PayPeriod.end_date >= start)
        .limit(1)
    )
    return result.scalar_one_or_none() is not None


async def create_weekly_periods(
    db, company_id: UUID, group: str, from_day: date, weeks: int, week_start_day: int
) -> list[PayPeriod]:
    """Add (not commit) missing weekly periods for one group. Never overlaps an existing period;
    days of a week already partly covered by an existing period get a short bridge period."""
    created = []
    for week_start_date, week_end_date in plan_weekly_periods(week_start_day, from_day, weeks):
        rows = await db.execute(
            select(PayPeriod.start_date, PayPeriod.end_date)
            .where(PayPeriod.company_id == company_id)
            .where(PayPeriod.period_group == group)
            .where(PayPeriod.start_date <= week_end_date)
            .where(PayPeriod.end_date >= week_start_date)
        )
        for start, end in uncovered_ranges(week_start_date, week_end_date, [tuple(r) for r in rows.all()]):
            period = PayPeriod(company_id=company_id, period_group=group, start_date=start, end_date=end, status="open")
            db.add(period)
            await db.flush()
            created.append(period)
    return created


@router.patch("/{pay_period_id}", response_model=PayPeriodResponse)
async def update_pay_period(
    pay_period_id: UUID,
    pay_period_data: PayPeriodUpdate,
    db: DB,
    current_user: CurrentAdmin,
) -> PayPeriod:
    result = await db.execute(
        select(PayPeriod).where(PayPeriod.id == pay_period_id, PayPeriod.company_id == current_user.company_id)
    )
    pay_period = result.scalar_one_or_none()

    if not pay_period:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Pay period not found",
        )

    update_data = pay_period_data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(pay_period, field, value)

    await db.commit()
    await db.refresh(pay_period)

    return pay_period


@router.post("/{pay_period_id}/close", response_model=PayPeriodResponse)
async def close_pay_period(
    pay_period_id: UUID,
    db: DB,
    current_user: CurrentAdmin,
) -> PayPeriod:
    result = await db.execute(
        select(PayPeriod).where(PayPeriod.id == pay_period_id, PayPeriod.company_id == current_user.company_id)
    )
    pay_period = result.scalar_one_or_none()

    if not pay_period:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Pay period not found",
        )

    if pay_period.status != "open":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Pay period is already '{pay_period.status}'",
        )

    pay_period.status = "closed"
    await db.commit()
    await db.refresh(pay_period)

    return pay_period
