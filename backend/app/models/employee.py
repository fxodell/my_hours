import uuid
from datetime import date, datetime
from typing import TYPE_CHECKING, Optional
from decimal import Decimal
from sqlalchemy import JSON, String, Boolean, Date, DateTime, Integer, Numeric, ForeignKey
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, UUIDMixin, TimestampMixin

if TYPE_CHECKING:
    from app.models.company import Company
    from app.models.timesheet import Timesheet


class Employee(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "employees"

    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    first_name: Mapped[str] = mapped_column(String(100), nullable=False)
    last_name: Mapped[str] = mapped_column(String(100), nullable=False)
    hire_date: Mapped[date] = mapped_column(Date, nullable=False)

    # Pay period group for staggered bi-weekly pay
    # 'A' or 'B' based on hire date
    pay_period_group: Mapped[str] = mapped_column(String(10), nullable=False)

    hourly_rate: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 2))
    is_manager: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_super_admin: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Full-time employees earn personal/sick time; part-time and temporary employees do not.
    pto_eligible: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true", nullable=False)

    # External system IDs
    engage_employee_id: Mapped[Optional[str]] = mapped_column(String(50))
    quickbooks_employee_id: Mapped[Optional[str]] = mapped_column(String(50))

    # Password reset
    reset_token: Mapped[Optional[str]] = mapped_column(String(255))
    reset_token_expires: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    # Sign-in security (see app/services/two_factor.py and ADR-013)
    # Bumped on password change/reset and 2FA reset: signs the user out everywhere.
    token_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    failed_login_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    locked_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    # Two-factor sign-in (authenticator app). The secret is stored encrypted.
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    totp_secret_enc: Mapped[Optional[str]] = mapped_column(String(255))
    totp_last_step: Mapped[Optional[int]] = mapped_column(Integer)  # last accepted 30-second step (no replays)
    totp_backup_codes: Mapped[Optional[list]] = mapped_column(JSON)  # SHA-256 hashes of unused backup codes

    # Relationships
    timesheets: Mapped[list["Timesheet"]] = relationship(
        back_populates="employee",
        foreign_keys="Timesheet.employee_id",
    )
    approved_timesheets: Mapped[list["Timesheet"]] = relationship(
        back_populates="approver",
        foreign_keys="Timesheet.approved_by",
    )

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}"

    def __repr__(self) -> str:
        return f"<Employee(id={self.id}, email='{self.email}')>"
