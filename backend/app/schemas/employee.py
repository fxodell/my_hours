from datetime import date
from decimal import Decimal
from typing import Optional
from uuid import UUID
from pydantic import BaseModel, EmailStr

from app.schemas.base import BaseSchema, TimestampSchema


class EmployeeBase(BaseSchema):
    email: EmailStr
    first_name: str
    last_name: str
    hire_date: date
    pay_period_group: str
    hourly_rate: Optional[Decimal] = None
    is_manager: bool = False
    is_admin: bool = False
    is_super_admin: bool = False
    is_active: bool = True
    pto_eligible: bool = True
    engage_employee_id: Optional[str] = None
    quickbooks_employee_id: Optional[str] = None


class EmployeeCreate(EmployeeBase):
    password: str
    company_id: Optional[UUID] = None  # If omitted, defaults to current user's company


class EmployeeUpdate(BaseModel):
    email: Optional[EmailStr] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    hire_date: Optional[date] = None
    pay_period_group: Optional[str] = None
    hourly_rate: Optional[Decimal] = None
    is_manager: Optional[bool] = None
    is_admin: Optional[bool] = None
    is_super_admin: Optional[bool] = None
    is_active: Optional[bool] = None
    pto_eligible: Optional[bool] = None
    engage_employee_id: Optional[str] = None
    quickbooks_employee_id: Optional[str] = None
    password: Optional[str] = None


class EmployeeResponse(TimestampSchema):
    """Full response schema for managers/admins — includes hourly_rate and integration IDs."""
    id: UUID
    email: str  # Use str instead of EmailStr to allow .local domains
    first_name: str
    last_name: str
    hire_date: date
    pay_period_group: str
    hourly_rate: Optional[Decimal] = None
    is_manager: bool
    is_admin: bool
    is_super_admin: bool
    is_active: bool
    pto_eligible: bool = True
    totp_enabled: bool = False
    engage_employee_id: Optional[str] = None
    quickbooks_employee_id: Optional[str] = None
    full_name: str
    company_id: UUID


class EmployeeSummaryResponse(TimestampSchema):
    """Reduced response schema for non-manager employees — omits hourly_rate and integration IDs."""
    id: UUID
    email: str
    first_name: str
    last_name: str
    hire_date: date
    pay_period_group: str
    is_manager: bool
    is_admin: bool
    is_super_admin: bool
    is_active: bool
    pto_eligible: bool = True
    full_name: str
    company_id: UUID


class EmployeeLogin(BaseModel):
    email: EmailStr
    password: str
