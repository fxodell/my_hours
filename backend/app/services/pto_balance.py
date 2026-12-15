"""Time-off (PTO) balances: personal, sick and holiday.

Rules (NFM PTO policy documents of 12/22/2021 and the 1/30/2024 Holiday and Sick Day updates,
plus the days-per-year table payroll has used since):
  - Personal + sick time is earned every two-week pay cycle and credited on payday.
    Days per year depend on completed service years; sick is a fixed number of days (4) and the rest
    is personal. One cycle earns 1/26 of the year's hours.
  - Earning starts after the new-hire wait (90 days). Part-time/temporary employees don't earn time off.
  - Optionally a cycle only earns time off if the employee has enough approved hours in it (80).
  - Only time off on APPROVED timesheets is taken off the balance. Draft/submitted time off is shown
    as "pending".
  - Sick time doesn't carry over. Unused personal time carries over by service-year tier and must be
    used in the first N (90) days of the new year, or it expires (payout per tier is requested by the
    employee and recorded by an admin as an adjustment).
  - Holidays are a separate bucket: the company's holiday list (7 days).
  - Admin adjustments: "set" (balance is X as of a date, e.g. official numbers) and "adjust" (+/- hours).
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Iterable, Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.employee import Employee
from app.models.pay_policy import CompanyHoliday, PayPolicy, PTOAdjustment
from app.models.pto_entry import PTOEntry
from app.models.time_entry import TimeEntry
from app.models.timesheet import Timesheet
from app.services.pay_calendar import (
    DEFAULT_WEEK_START_DAY,
    PayCycle,
    cycle_anchor,
    cycle_containing,
    cycles_with_payday_in,
)

CYCLES_PER_YEAR = 26
BUCKETS = ("personal", "sick")

DEFAULT_DAYS_BY_SERVICE_YEAR = {"1": 9, "2": 9, "3": 10, "4": 11, "5": 12, "6": 13, "7": 14, "8": 15, "9": 16, "10": 17}
DEFAULT_CARRYOVER_TIERS = [{"min_years": 3, "payout_pct": 50}, {"min_years": 5, "payout_pct": 100}]


@dataclass
class Rules:
    configured: bool
    week_start_day: int
    anchor_a: date
    anchor_b: Optional[date]
    payday_offset: int
    hours_per_day: float
    sick_days: float
    days_by_service_year: dict
    new_hire_wait_days: int
    min_cycle_hours: Optional[float]
    tracking_start: Optional[date]
    carryover_tiers: list
    carryover_use_days: int

    @classmethod
    def from_policy(cls, p: PayPolicy | None) -> "Rules":
        if p is None:
            return cls(
                configured=False, week_start_day=DEFAULT_WEEK_START_DAY, anchor_a=date(2026, 1, 3), anchor_b=None,
                payday_offset=6, hours_per_day=8.0, sick_days=4.0,
                days_by_service_year=dict(DEFAULT_DAYS_BY_SERVICE_YEAR), new_hire_wait_days=90,
                min_cycle_hours=None, tracking_start=None, carryover_tiers=list(DEFAULT_CARRYOVER_TIERS),
                carryover_use_days=90,
            )
        return cls(
            configured=True, week_start_day=p.week_start_day, anchor_a=p.cycle_anchor_end_a,
            anchor_b=p.cycle_anchor_end_b, payday_offset=p.payday_offset_days, hours_per_day=float(p.hours_per_day),
            sick_days=float(p.sick_days_per_year), days_by_service_year=dict(p.days_by_service_year),
            new_hire_wait_days=p.new_hire_wait_days,
            min_cycle_hours=float(p.min_cycle_hours) if p.min_cycle_hours is not None else None,
            tracking_start=p.tracking_start_date, carryover_tiers=list(p.carryover_tiers or []),
            carryover_use_days=p.carryover_use_days,
        )


@dataclass
class Emp:
    hire_date: date
    group: str
    pto_eligible: bool


@dataclass
class Adj:
    bucket: str
    kind: str
    effective_date: date
    hours: float
    reason: str = ""
    id: Optional[str] = None


@dataclass
class Entry:
    day: date
    pto_type: str
    hours: float
    status: str  # timesheet status
    notes: Optional[str] = None
    id: Optional[str] = None
    timesheet_id: Optional[str] = None

    @property
    def approved(self) -> bool:
        return self.status == "approved"


@dataclass
class Inputs:
    rules: Rules
    emp: Emp
    adjustments: list[Adj] = field(default_factory=list)
    entries: list[Entry] = field(default_factory=list)
    approved_hours_by_day: dict = field(default_factory=dict)   # date -> approved work + PTO hours
    unapproved_days: set = field(default_factory=set)            # dates that have entries on non-approved timesheets
    holidays: list[tuple[date, str]] = field(default_factory=list)


# ---------------------------------------------------------------------------- policy math
def service_years(hire: date, at: date) -> int:
    return max(0, at.year - hire.year - ((at.month, at.day) < (hire.month, hire.day)))


def days_for(rules: Rules, sy: int) -> float:
    t = {int(k): float(v) for k, v in rules.days_by_service_year.items()}
    if not t:
        return 0.0
    if sy < 1:
        return t[min(t)]
    if sy in t:
        return t[sy]
    top = max(t)
    return t[top] + (sy - top) if sy > top else t[max(k for k in t if k < sy)]


def rate_at(rules: Rules, hire: date, day: date) -> dict:
    sy = service_years(hire, day)
    total = days_for(rules, sy)
    hpd = rules.hours_per_day
    sick_days = min(rules.sick_days, total)
    return {
        "service_years": sy,
        "total_days": total,
        "personal": (total - sick_days) * hpd / CYCLES_PER_YEAR,
        "sick": sick_days * hpd / CYCLES_PER_YEAR,
    }


def carryover_tier(rules: Rules, years: int) -> Optional[dict]:
    tiers = sorted(rules.carryover_tiers, key=lambda t: t["min_years"])
    hit = None
    for t in tiers:
        if years >= t["min_years"]:
            hit = t
    return hit


def _cycles(inp: Inputs, first: date, last: date) -> list[PayCycle]:
    r = inp.rules
    anchor = cycle_anchor(r.anchor_a, r.anchor_b, inp.emp.group)
    return cycles_with_payday_in(anchor, r.payday_offset, first, last)


def _cycle_status(inp: Inputs, c: PayCycle, as_of: date) -> str:
    """credited | future | not_eligible | waiting_period | below_minimum | waiting_approval"""
    r, e = inp.rules, inp.emp
    if not e.pto_eligible:
        return "not_eligible"
    if c.start < e.hire_date + timedelta(days=r.new_hire_wait_days):
        return "waiting_period"
    if c.payday > as_of:
        return "future"
    if r.min_cycle_hours and r.tracking_start and c.start >= r.tracking_start:
        days = [c.start + timedelta(days=i) for i in range(14)]
        hours = sum(inp.approved_hours_by_day.get(d, 0.0) for d in days)
        if hours + 1e-9 < r.min_cycle_hours:
            return "waiting_approval" if any(d in inp.unapproved_days for d in days) else "below_minimum"
    return "credited"


def _latest_set(adjs: Iterable[Adj], bucket: str, first: date, last: date) -> Optional[Adj]:
    best = None
    for a in adjs:
        if a.bucket == bucket and a.kind == "set" and first <= a.effective_date <= last:
            if best is None or a.effective_date >= best.effective_date:
                best = a
    return best


def _bucket_year(inp: Inputs, bucket: str, year: int, as_of: date, depth: int = 0) -> dict:
    """Balance of one bucket at `as_of` (inside `year`)."""
    r, e = inp.rules, inp.emp
    jan1, dec31_prev = date(year, 1, 1), date(year - 1, 12, 31)
    s = _latest_set(inp.adjustments, bucket, jan1, as_of)
    carry = None
    if s is not None:
        base, base_date = s.hours, s.effective_date
        source = {"kind": "set", "date": s.effective_date.isoformat(), "hours": s.hours, "reason": s.reason}
    else:
        base, base_date = 0.0, dec31_prev
        source = {"kind": "start_of_year", "date": jan1.isoformat(), "hours": 0.0, "reason": ""}
        tracked_before = any(a.bucket == bucket and a.kind == "set" and a.effective_date <= dec31_prev
                             for a in inp.adjustments)
        if bucket == "personal" and tracked_before and depth < 50:
            prev = _bucket_year(inp, bucket, year - 1, dec31_prev, depth + 1)
            left = max(0.0, prev["available"])
            sy = service_years(e.hire_date, dec31_prev)
            tier = carryover_tier(r, sy)
            deadline = jan1 + timedelta(days=r.carryover_use_days - 1)
            carry = {
                "hours": left if tier else 0.0,
                "forfeited_dec31": 0.0 if tier else left,
                "use_by": deadline.isoformat(),
                "payout_pct": tier["payout_pct"] if tier else 0,
                "used": 0.0, "expired": 0.0, "remaining": 0.0,
            }
            base = carry["hours"]
            source = {"kind": "carryover", "date": jan1.isoformat(), "hours": base,
                      "reason": f"Carried over from {year - 1}"}

    accrued = 0.0
    for c in _cycles(inp, base_date + timedelta(days=1), as_of):
        if c.payday.year != year:
            continue
        if _cycle_status(inp, c, as_of) == "credited":
            accrued += rate_at(r, e.hire_date, c.end)[bucket]

    adjust = sum(a.hours for a in inp.adjustments
                 if a.bucket == bucket and a.kind == "adjust" and base_date < a.effective_date <= as_of)
    used = sum(x.hours for x in inp.entries
               if x.pto_type == bucket and x.approved and base_date < x.day <= as_of)
    expired = 0.0
    if carry is not None and carry["hours"] > 0:
        deadline = date.fromisoformat(carry["use_by"])
        used_by_deadline = sum(x.hours for x in inp.entries
                               if x.pto_type == "personal" and x.approved and jan1 <= x.day <= min(deadline, as_of))
        carry["used"] = min(carry["hours"], used_by_deadline)
        if as_of > deadline:
            expired = max(0.0, carry["hours"] - used_by_deadline)
            carry["expired"] = expired
        carry["remaining"] = 0.0 if as_of > deadline else carry["hours"] - carry["used"]
    available = base + accrued + adjust - used - expired
    return {"available": available, "base": source, "accrued_since_base": accrued, "adjustments": adjust,
            "used_since_base": used, "carryover": carry}


def compute(inp: Inputs, as_of: date) -> dict:
    r, e = inp.rules, inp.emp
    year = as_of.year
    jan1, dec31 = date(year, 1, 1), date(year, 12, 31)
    cycles = _cycles(inp, jan1, dec31)
    cycle_rows = []
    earned = defaultdict(float)
    future = defaultdict(float)
    for c in cycles:
        st = _cycle_status(inp, c, as_of)
        rate = rate_at(r, e.hire_date, c.end)
        if st == "credited":
            for b in BUCKETS:
                earned[b] += rate[b]
        elif st == "future":
            for b in BUCKETS:
                future[b] += rate[b]
        cycle_rows.append({"start": c.start.isoformat(), "end": c.end.isoformat(), "payday": c.payday.isoformat(),
                           "status": st, "personal": round(rate["personal"], 4), "sick": round(rate["sick"], 4)})

    out: dict = {"as_of": as_of.isoformat(), "year": year, "policy_configured": r.configured,
                 "hours_per_day": r.hours_per_day, "pto_eligible": e.pto_eligible,
                 "service_years": service_years(e.hire_date, as_of), "hire_date": e.hire_date.isoformat(),
                 "pay_group": e.group}
    year_entries = [x for x in inp.entries if x.day.year == year]
    for b in BUCKETS:
        res = _bucket_year(inp, b, year, as_of)
        used_ytd = sum(x.hours for x in year_entries if x.pto_type == b and x.approved and x.day <= as_of)
        pending = sum(x.hours for x in year_entries if x.pto_type == b and not x.approved)
        scheduled = sum(x.hours for x in year_entries if x.pto_type == b and x.approved and x.day > as_of)
        avail = res["available"]
        out[b] = {
            "available": round(avail, 2),
            "pending": round(pending, 2),
            "available_after_pending": round(avail - pending, 2),
            "used_ytd": round(used_ytd, 2),
            "scheduled": round(scheduled, 2),
            "earned_ytd": round(earned[b], 2),
            "future_this_year": round(future[b], 2),
            "year_end": round(avail - pending + future[b], 2),
            "base": res["base"],
            "carryover": res["carryover"],
        }

    hol = sorted(inp.holidays)
    hol_dates = {d for d, _ in hol}
    used_hol = sum(x.hours for x in year_entries if x.pto_type == "holiday" and x.approved)
    out["holiday"] = {
        "total_days": len(hol),
        "used_hours": round(used_hol, 2),
        "left_days": sum(1 for d, _ in hol if d >= as_of),
        "list": [{"date": d.isoformat(), "name": n, "past": d < as_of} for d, n in hol],
    }

    now = rate_at(r, e.hire_date, as_of)
    out["rate"] = {"personal_per_cycle": round(now["personal"], 4), "sick_per_cycle": round(now["sick"], 4),
                   "days_per_year": now["total_days"], "sick_days_per_year": min(r.sick_days, now["total_days"])}
    anchor = cycle_anchor(r.anchor_a, r.anchor_b, e.group)
    cur = cycle_containing(anchor, r.payday_offset, as_of)
    nxt = [c for c in cycle_rows if c["payday"] > as_of.isoformat()]
    out["current_cycle"] = {"start": cur.start.isoformat(), "end": cur.end.isoformat(), "payday": cur.payday.isoformat()}
    out["next_payday"] = nxt[0]["payday"] if nxt else None
    out["cycles"] = cycle_rows

    sy_dec31 = service_years(e.hire_date, dec31)
    tier = carryover_tier(r, sy_dec31)
    use_by = date(year + 1, 1, 1) + timedelta(days=r.carryover_use_days - 1)
    out["carryover_rule"] = {
        "service_years_at_year_end": sy_dec31,
        "carries_over": bool(tier),
        "payout_pct": tier["payout_pct"] if tier else 0,
        "use_by": use_by.isoformat() if tier else None,
    }

    history = sorted(year_entries, key=lambda x: (x.day, x.pto_type), reverse=True)
    out["history"] = [{"id": x.id, "timesheet_id": x.timesheet_id, "date": x.day.isoformat(), "type": x.pto_type,
                       "hours": x.hours, "status": x.status, "counted": x.approved, "notes": x.notes} for x in history]

    warnings = []
    if not r.configured:
        warnings.append("Time-off policy not set up for this company yet; using default NFM rules.")
    if not e.pto_eligible:
        warnings.append("This employee is not eligible to earn personal/sick time (part-time or temporary).")
    for b in BUCKETS:
        if out[b]["available"] < 0:
            warnings.append(f"{b.capitalize()} balance is negative.")
    odd = sorted({x.day for x in year_entries if x.pto_type == "holiday" and hol and x.day not in hol_dates})
    if odd:
        warnings.append("Holiday time entered on days that are not company holidays: "
                        + ", ".join(d.isoformat() for d in odd))
    out["warnings"] = warnings
    return out


# ---------------------------------------------------------------------------- database loading
async def get_policy(db: AsyncSession, company_id: UUID) -> PayPolicy | None:
    res = await db.execute(select(PayPolicy).where(PayPolicy.company_id == company_id))
    return res.scalar_one_or_none()


async def load_inputs(db: AsyncSession, employee: Employee, as_of: date, policy: PayPolicy | None = None,
                      policy_loaded: bool = False) -> Inputs:
    if not policy_loaded:
        policy = await get_policy(db, employee.company_id)
    rules = Rules.from_policy(policy)
    emp = Emp(employee.hire_date, employee.pay_period_group, bool(getattr(employee, "pto_eligible", True)))

    adjs = (await db.execute(
        select(PTOAdjustment).where(PTOAdjustment.employee_id == employee.id)
        .where(PTOAdjustment.effective_date <= date(as_of.year, 12, 31))
    )).scalars().all()

    # All years up to as_of's year (carryover may look back), only this employee's timesheets.
    pto_rows = (await db.execute(
        select(PTOEntry, Timesheet.status)
        .join(Timesheet, PTOEntry.timesheet_id == Timesheet.id)
        .where(Timesheet.employee_id == employee.id)
        .where(PTOEntry.pto_date <= date(as_of.year, 12, 31))
    )).all()
    entries = [Entry(p.pto_date, p.pto_type, float(p.hours), st, p.notes, str(p.id), str(p.timesheet_id))
               for p, st in pto_rows]

    approved_hours: dict = defaultdict(float)
    unapproved: set = set()
    if rules.min_cycle_hours and rules.tracking_start:
        start = rules.tracking_start
        te_rows = (await db.execute(
            select(TimeEntry.work_date, TimeEntry.hours, Timesheet.status)
            .join(Timesheet, TimeEntry.timesheet_id == Timesheet.id)
            .where(Timesheet.employee_id == employee.id)
            .where(TimeEntry.work_date >= start)
        )).all()
        for d, h, st in te_rows:
            if st == "approved":
                approved_hours[d] += float(h)
            else:
                unapproved.add(d)
        for x in entries:
            if x.day >= start:
                if x.approved:
                    approved_hours[x.day] += x.hours
                else:
                    unapproved.add(x.day)

    hol_rows = (await db.execute(
        select(CompanyHoliday).where(CompanyHoliday.company_id == employee.company_id)
        .where(CompanyHoliday.holiday_date >= date(as_of.year, 1, 1))
        .where(CompanyHoliday.holiday_date <= date(as_of.year, 12, 31))
    )).scalars().all()

    return Inputs(
        rules=rules, emp=emp,
        adjustments=[Adj(a.bucket, a.kind, a.effective_date, float(a.hours), a.reason, str(a.id)) for a in adjs],
        entries=entries, approved_hours_by_day=dict(approved_hours), unapproved_days=unapproved,
        holidays=[(h.holiday_date, h.name) for h in hol_rows],
    )


async def balance_for(db: AsyncSession, employee: Employee, as_of: date) -> dict:
    inp = await load_inputs(db, employee, as_of)
    return compute(inp, as_of)
