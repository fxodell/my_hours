"""Per-company pay calendar and time-off (PTO) policy, company holidays, and PTO balance adjustments.

A company with no PayPolicy row gets Sunday-start (Sun-Sat) weeks and the default PTO rules in
app/services/pto_balance.py.
"""
import uuid
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    JSON,
    CheckConstraint,
    Date,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDMixin
from app.models.employee import Employee


class PayPolicy(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "pay_policies"
    __table_args__ = (
        UniqueConstraint("company_id", name="uq_pay_policy_company"),
        CheckConstraint("week_start_day >= 0 AND week_start_day <= 6", name="ck_pay_policy_week_start_day"),
    )

    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )

    # ---- pay calendar ----
    # Python weekday of the first day of a timesheet week: 0 = Monday ... 6 = Sunday.
    week_start_day: Mapped[int] = mapped_column(Integer, nullable=False, default=6)
    # Last day (a Saturday for Sun-Sat weeks) of any two-week pay cycle, per pay group.
    # Group B defaults to one week after group A when not set.
    cycle_anchor_end_a: Mapped[date] = mapped_column(Date, nullable=False)
    cycle_anchor_end_b: Mapped[Optional[date]] = mapped_column(Date)
    payday_offset_days: Mapped[int] = mapped_column(Integer, nullable=False, default=6)

    # ---- time off ----
    hours_per_day: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=Decimal("8"))
    sick_days_per_year: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=Decimal("4"))
    # Personal + sick days per year by completed service years, e.g. {"1": 9, "2": 9, "3": 10, ...}.
    # Years past the last key add one day per year.
    days_by_service_year: Mapped[dict] = mapped_column(JSON, nullable=False)
    new_hire_wait_days: Mapped[int] = mapped_column(Integer, nullable=False, default=90)
    # A pay cycle only earns time off if the employee has at least this many approved hours in it
    # (work + PTO + holiday). Checked only for cycles that start on or after tracking_start_date.
    min_cycle_hours: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 2))
    tracking_start_date: Mapped[Optional[date]] = mapped_column(Date)
    # Unused personal time: [{"min_years": 3, "payout_pct": 50}, {"min_years": 5, "payout_pct": 100}]
    # (completed service years at Dec 31). Below the lowest tier, unused personal time is forfeited.
    carryover_tiers: Mapped[list] = mapped_column(JSON, nullable=False)
    carryover_use_days: Mapped[int] = mapped_column(Integer, nullable=False, default=90)


class CompanyHoliday(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "company_holidays"
    __table_args__ = (UniqueConstraint("company_id", "holiday_date", name="uq_company_holiday_date"),)

    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    holiday_date: Mapped[date] = mapped_column(Date, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)


class PTOAdjustment(Base, UUIDMixin, TimestampMixin):
    """A manual change to an employee's balance.

    kind = "set":    the balance IS `hours` at the end of effective_date (e.g. official numbers from payroll).
    kind = "adjust": add `hours` (negative to subtract) on effective_date (corrections, restorations, payouts).
    """

    __tablename__ = "pto_adjustments"
    __table_args__ = (
        CheckConstraint("bucket IN ('personal', 'sick')", name="ck_pto_adjustment_bucket"),
        CheckConstraint("kind IN ('set', 'adjust')", name="ck_pto_adjustment_kind"),
    )

    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    employee_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("employees.id", ondelete="CASCADE"), nullable=False, index=True
    )
    bucket: Mapped[str] = mapped_column(String(20), nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    effective_date: Mapped[date] = mapped_column(Date, nullable=False)
    hours: Mapped[Decimal] = mapped_column(Numeric(7, 2), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("employees.id"))

    employee: Mapped[Employee] = relationship(foreign_keys=[employee_id])
    author: Mapped[Optional[Employee]] = relationship(foreign_keys=[created_by])
