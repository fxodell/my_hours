"""add_pto_balances

Revision ID: j5k6l7m8n9o0
Revises: i3j4k5l6m7n8
Create Date: 2026-12-03 00:00:00.000000

Time-off balances:
- pay_policies: per-company pay calendar (week start day, two-week cycle anchor, payday) and
  PTO rules. Companies without a row use Sunday-start (Sun-Sat) weeks and default PTO rules.
- company_holidays: the company's paid holidays.
- pto_adjustments: admin "set balance" / "+/- hours" entries (opening balances, corrections, payouts).
- employees.pto_eligible: full-time employees earn time off; part-time/temporary don't.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "j5k6l7m8n9o0"
down_revision: Union[str, None] = "i3j4k5l6m7n8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _timestamps():
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    ]


def upgrade() -> None:
    op.add_column(
        "employees",
        sa.Column("pto_eligible", sa.Boolean(), server_default=sa.text("true"), nullable=False),
    )

    op.create_table(
        "pay_policies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("week_start_day", sa.Integer(), nullable=False),
        sa.Column("cycle_anchor_end_a", sa.Date(), nullable=False),
        sa.Column("cycle_anchor_end_b", sa.Date(), nullable=True),
        sa.Column("payday_offset_days", sa.Integer(), nullable=False),
        sa.Column("hours_per_day", sa.Numeric(5, 2), nullable=False),
        sa.Column("sick_days_per_year", sa.Numeric(5, 2), nullable=False),
        sa.Column("days_by_service_year", sa.JSON(), nullable=False),
        sa.Column("new_hire_wait_days", sa.Integer(), nullable=False),
        sa.Column("min_cycle_hours", sa.Numeric(6, 2), nullable=True),
        sa.Column("tracking_start_date", sa.Date(), nullable=True),
        sa.Column("carryover_tiers", sa.JSON(), nullable=False),
        sa.Column("carryover_use_days", sa.Integer(), nullable=False),
        *_timestamps(),
        sa.UniqueConstraint("company_id", name="uq_pay_policy_company"),
        sa.CheckConstraint("week_start_day >= 0 AND week_start_day <= 6", name="ck_pay_policy_week_start_day"),
    )
    op.create_index("ix_pay_policies_company_id", "pay_policies", ["company_id"])

    op.create_table(
        "company_holidays",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("holiday_date", sa.Date(), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        *_timestamps(),
        sa.UniqueConstraint("company_id", "holiday_date", name="uq_company_holiday_date"),
    )
    op.create_index("ix_company_holidays_company_id", "company_holidays", ["company_id"])

    op.create_table(
        "pto_adjustments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("employees.id", ondelete="CASCADE"), nullable=False),
        sa.Column("bucket", sa.String(20), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("effective_date", sa.Date(), nullable=False),
        sa.Column("hours", sa.Numeric(7, 2), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("employees.id"), nullable=True),
        *_timestamps(),
        sa.CheckConstraint("bucket IN ('personal', 'sick')", name="ck_pto_adjustment_bucket"),
        sa.CheckConstraint("kind IN ('set', 'adjust')", name="ck_pto_adjustment_kind"),
    )
    op.create_index("ix_pto_adjustments_company_id", "pto_adjustments", ["company_id"])
    op.create_index("ix_pto_adjustments_employee_id", "pto_adjustments", ["employee_id"])


def downgrade() -> None:
    op.drop_index("ix_pto_adjustments_employee_id", table_name="pto_adjustments")
    op.drop_index("ix_pto_adjustments_company_id", table_name="pto_adjustments")
    op.drop_table("pto_adjustments")
    op.drop_index("ix_company_holidays_company_id", table_name="company_holidays")
    op.drop_table("company_holidays")
    op.drop_index("ix_pay_policies_company_id", table_name="pay_policies")
    op.drop_table("pay_policies")
    op.drop_column("employees", "pto_eligible")
