from datetime import date
from decimal import Decimal
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.base import BaseSchema, TimestampSchema


class CarryoverTier(BaseModel):
    min_years: int = Field(ge=0, le=60)
    payout_pct: int = Field(ge=0, le=100)


class PayPolicyBase(BaseSchema):
    week_start_day: int = Field(6, ge=0, le=6, description="0 = Monday ... 6 = Sunday")
    cycle_anchor_end_a: date
    cycle_anchor_end_b: Optional[date] = None
    payday_offset_days: int = Field(6, ge=0, le=31)
    hours_per_day: Decimal = Field(Decimal("8"), gt=0, le=24)
    sick_days_per_year: Decimal = Field(Decimal("4"), ge=0, le=60)
    days_by_service_year: dict[str, float]
    new_hire_wait_days: int = Field(90, ge=0, le=730)
    min_cycle_hours: Optional[Decimal] = Field(None, ge=0, le=200)
    tracking_start_date: Optional[date] = None
    carryover_tiers: list[CarryoverTier] = []
    carryover_use_days: int = Field(90, ge=0, le=366)

    @field_validator("days_by_service_year")
    @classmethod
    def check_days(cls, v: dict[str, float]) -> dict[str, float]:
        if not v:
            raise ValueError("days_by_service_year needs at least one entry")
        for k, days in v.items():
            if not k.isdigit() or int(k) < 1:
                raise ValueError("days_by_service_year keys must be service years 1, 2, 3, ...")
            if days < 0 or days > 60:
                raise ValueError("days per year must be between 0 and 60")
        return {str(int(k)): float(d) for k, d in sorted(v.items(), key=lambda kv: int(kv[0]))}

    @model_validator(mode="after")
    def check_anchor(self):
        # the anchor must be the last day of a week
        if (self.cycle_anchor_end_a.weekday() + 1) % 7 != self.week_start_day:
            raise ValueError("cycle_anchor_end_a must be the last day of a week (the day before the week start day)")
        if self.cycle_anchor_end_b and (self.cycle_anchor_end_b.weekday() + 1) % 7 != self.week_start_day:
            raise ValueError("cycle_anchor_end_b must be the last day of a week")
        return self


class PayPolicyUpdate(PayPolicyBase):
    pass


class PayPolicyResponse(PayPolicyBase):
    configured: bool
    company_id: UUID

    @model_validator(mode="after")
    def check_anchor(self):  # stored values are trusted
        return self


class HolidayCreate(BaseModel):
    holiday_date: date
    name: str = Field(min_length=1, max_length=100)


class HolidayResponse(TimestampSchema):
    id: UUID
    company_id: UUID
    holiday_date: date
    name: str


class AdjustmentCreate(BaseModel):
    employee_id: UUID
    bucket: str
    kind: str
    effective_date: date
    hours: Decimal = Field(ge=Decimal("-2000"), le=Decimal("2000"))
    reason: str = Field(min_length=3, max_length=500)

    @field_validator("bucket")
    @classmethod
    def check_bucket(cls, v: str) -> str:
        if v not in ("personal", "sick"):
            raise ValueError("bucket must be 'personal' or 'sick'")
        return v

    @field_validator("kind")
    @classmethod
    def check_kind(cls, v: str) -> str:
        if v not in ("set", "adjust"):
            raise ValueError("kind must be 'set' or 'adjust'")
        return v


class AdjustmentResponse(TimestampSchema):
    id: UUID
    company_id: UUID
    employee_id: UUID
    bucket: str
    kind: str
    effective_date: date
    hours: Decimal
    reason: str
    created_by: Optional[UUID] = None
    created_by_name: Optional[str] = None
