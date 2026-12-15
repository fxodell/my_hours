"""
Ensure open weekly pay periods exist for all active companies (groups A and B).

Weeks start on the company's pay policy week start day, or Sunday (Sun-Sat weeks) if the
company has no pay policy. Existing Mon-Sun weeks are bridged, never overlapped.

Idempotent: skips periods that already exist for a company/group/start date.
Intended to run daily via cron so the current week is always available.

Usage:
  From repo root:  python backend/scripts/generate_pay_periods.py
  Docker:          docker compose exec backend python scripts/generate_pay_periods.py
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date, timedelta
from pathlib import Path

_backend = Path(__file__).resolve().parent.parent
_root = _backend.parent
sys.path.insert(0, str(_backend))

_env_file = _root / ".env"
if _env_file.exists():
    env = {}
    for line in _env_file.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            env[key.strip()] = value.strip().strip("'\"")
    url_sync = env.get("DATABASE_URL_SYNC")
    if not url_sync and all(env.get(k) for k in ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB")):
        host = env.get("POSTGRES_HOST", "localhost")
        url_sync = "postgresql+psycopg2://{user}:{pw}@{host}:5432/{db}".format(
            user=env["POSTGRES_USER"], pw=env["POSTGRES_PASSWORD"], host=host, db=env["POSTGRES_DB"]
        )
    if url_sync:
        os.environ["DATABASE_URL_SYNC"] = url_sync
    if env.get("DATABASE_URL"):
        os.environ["DATABASE_URL"] = env["DATABASE_URL"]

from sqlalchemy import select

from app.core.database import SyncSessionLocal
from app.models.company import Company
from app.models.pay_period import PayPeriod
from app.models.pay_policy import PayPolicy
from app.services.pay_calendar import DEFAULT_WEEK_START_DAY, plan_weekly_periods, uncovered_ranges

PERIOD_GROUPS = ("A", "B")
DEFAULT_WEEKS = 8


def company_week_start_day(session, company: Company) -> int:
    policy = session.execute(select(PayPolicy).where(PayPolicy.company_id == company.id)).scalar_one_or_none()
    return policy.week_start_day if policy else DEFAULT_WEEK_START_DAY


def ensure_pay_periods(session, company: Company, today: date, weeks: int) -> list[PayPeriod]:
    """Weekly periods from the week containing `today`, on the company's week start day.

    Bridges from legacy periods (e.g. Mon-Sun) without overlapping any existing period.
    """
    created: list[PayPeriod] = []
    week_start_day = company_week_start_day(session, company)

    for period_group in PERIOD_GROUPS:
        for week_start_date, week_end_date in plan_weekly_periods(week_start_day, today, weeks):
            existing = session.execute(
                select(PayPeriod.start_date, PayPeriod.end_date).where(
                    PayPeriod.company_id == company.id,
                    PayPeriod.period_group == period_group,
                    PayPeriod.start_date <= week_end_date,
                    PayPeriod.end_date >= week_start_date,
                )
            ).all()
            for period_start, period_end in uncovered_ranges(week_start_date, week_end_date, [tuple(r) for r in existing]):
                pay_period = PayPeriod(
                    company_id=company.id,
                    period_group=period_group,
                    start_date=period_start,
                    end_date=period_end,
                    status="open",
                )
                session.add(pay_period)
                session.flush()
                created.append(pay_period)

    return created


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate missing weekly pay periods.")
    parser.add_argument(
        "--weeks",
        type=int,
        default=int(os.environ.get("PAY_PERIOD_WEEKS", DEFAULT_WEEKS)),
        help=f"Number of weekly periods to ensure from the current week (default: {DEFAULT_WEEKS})",
    )
    args = parser.parse_args()

    if args.weeks < 1:
        print("ERROR --weeks must be at least 1", file=sys.stderr)
        return 1

    today = date.today()
    total_created = 0

    with SyncSessionLocal() as session:
        companies = list(
            session.execute(select(Company).where(Company.is_active.is_(True)).order_by(Company.name))
            .scalars()
            .all()
        )

        if not companies:
            print("No active companies found")
            return 0

        for company in companies:
            created = ensure_pay_periods(session, company, today, args.weeks)
            if created:
                session.commit()
                for period in created:
                    print(
                        f"Created {company.slug} group {period.period_group}: "
                        f"{period.start_date} to {period.end_date}"
                    )
                total_created += len(created)
            else:
                print(f"Up to date: {company.slug} ({args.weeks} weeks from {today})")

    print(f"Done. Created {total_created} pay period(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
