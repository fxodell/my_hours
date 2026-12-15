"""Pay calendar: timesheet weeks, two-week pay cycles and paydays.

Pure functions (no database access) so the API, the cron script and tests share one implementation.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

DEFAULT_WEEK_START_DAY = 6  # Sunday (Sun-Sat weeks); used when a company has no PayPolicy row
WEEKDAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def week_start(day: date, week_start_day: int) -> date:
    """First day of the timesheet week that contains `day` (week_start_day: 0 = Monday ... 6 = Sunday)."""
    return day - timedelta(days=(day.weekday() - week_start_day) % 7)


def plan_weekly_periods(week_start_day: int, from_day: date, weeks: int) -> list[tuple[date, date]]:
    """Aligned weekly (start, end) periods, starting with the week that contains `from_day`."""
    first = week_start(from_day, week_start_day)
    return [(first + timedelta(days=7 * i), first + timedelta(days=7 * i + 6)) for i in range(weeks)]


def uncovered_ranges(start: date, end: date, existing: list[tuple[date, date]]) -> list[tuple[date, date]]:
    """Parts of [start, end] not covered by any existing (start, end) period.

    Used when switching week start days (e.g. older Mon-Sun weeks to Sun-Sat): the uncovered days
    become short "bridge" periods, so no day is covered twice or skipped.
    """
    out: list[tuple[date, date]] = []
    cursor = start
    for s, e in sorted(existing):
        if e < cursor or s > end:
            continue
        if s > cursor:
            out.append((cursor, min(end, s - timedelta(days=1))))
        cursor = max(cursor, e + timedelta(days=1))
        if cursor > end:
            break
    if cursor <= end:
        out.append((cursor, end))
    return out


@dataclass(frozen=True)
class PayCycle:
    start: date
    end: date
    payday: date


def cycle_anchor(anchor_a: date, anchor_b: date | None, group: str) -> date:
    if group == "B":
        return anchor_b or (anchor_a + timedelta(days=7))
    return anchor_a


def cycles_with_payday_in(anchor_end: date, payday_offset: int, first: date, last: date) -> list[PayCycle]:
    """Every two-week cycle whose payday falls in [first, last]."""
    off = timedelta(days=payday_offset)
    # step back from the anchor to a cycle whose payday is before `first`
    n = ((anchor_end + off) - first).days // 14 + 1
    end = anchor_end - timedelta(days=14 * n)
    out: list[PayCycle] = []
    while end + off <= last:
        if end + off >= first:
            out.append(PayCycle(end - timedelta(days=13), end, end + off))
        end += timedelta(days=14)
    return out


def cycle_containing(anchor_end: date, payday_offset: int, day: date) -> PayCycle:
    k = (anchor_end - day).days // 14
    end = anchor_end - timedelta(days=14 * k)
    if end < day:
        end += timedelta(days=14)
    return PayCycle(end - timedelta(days=13), end, end + timedelta(days=payday_offset))


def nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """n-th (1-based) weekday of a month; n = -1 for the last one."""
    if n > 0:
        d = date(year, month, 1)
        d += timedelta(days=(weekday - d.weekday()) % 7)
        return d + timedelta(days=7 * (n - 1))
    d = date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def nfm_standard_holidays(year: int) -> list[tuple[date, str]]:
    """The 7 holidays in NFM's Holiday PTO policy (updated Jan 2024)."""
    thanksgiving = nth_weekday(year, 11, 3, 4)
    return [
        (date(year, 1, 1), "New Year's Day"),
        (nth_weekday(year, 5, 0, -1), "Memorial Day"),
        (date(year, 7, 4), "Independence Day"),
        (nth_weekday(year, 9, 0, 1), "Labor Day"),
        (thanksgiving, "Thanksgiving Day"),
        (thanksgiving + timedelta(days=1), "Day after Thanksgiving"),
        (date(year, 12, 25), "Christmas Day"),
    ]
