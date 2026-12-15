"""Time-off balances: pay calendar, balance math, and the /api/pto endpoints."""
from datetime import date, timedelta

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token, get_password_hash
from app.models.company import Company
from app.models.employee import Employee
from app.models.pay_period import PayPeriod
from app.models.pto_entry import PTOEntry
from app.models.time_entry import TimeEntry
from app.models.timesheet import Timesheet
from app.services.pay_calendar import (
    cycle_containing,
    cycles_with_payday_in,
    nfm_standard_holidays,
    plan_weekly_periods,
    uncovered_ranges,
    week_start,
)
from app.services.pto_balance import Adj, Emp, Entry, Inputs, Rules, compute, days_for, service_years

SUN = 6
NFM_POLICY = {
    "week_start_day": 6,
    "cycle_anchor_end_a": "2026-01-03",
    "payday_offset_days": 6,
    "hours_per_day": 8,
    "sick_days_per_year": 4,
    "days_by_service_year": {"1": 9, "2": 9, "3": 10, "4": 11, "5": 12, "6": 13, "7": 14},
    "new_hire_wait_days": 90,
    "carryover_tiers": [{"min_years": 3, "payout_pct": 50}, {"min_years": 5, "payout_pct": 100}],
    "carryover_use_days": 90,
}


def nfm_rules(**kw) -> Rules:
    r = Rules.from_policy(None)
    r.configured = True
    r.week_start_day = SUN
    for k, v in kw.items():
        setattr(r, k, v)
    return r


# ---------------------------------------------------------------------------- pay calendar
def test_week_start_sunday():
    assert week_start(date(2026, 12, 3), SUN) == date(2026, 11, 29)   # Thu -> Sun
    assert week_start(date(2026, 11, 29), SUN) == date(2026, 11, 29)  # Sun stays
    assert week_start(date(2026, 12, 5), SUN) == date(2026, 11, 29)   # Sat -> Sun before


def test_uncovered_ranges_bridge_legacy_weeks():
    # Legacy Mon-Sun week Nov 30 - Dec 6; new Sun-Sat weeks
    legacy = [(date(2026, 11, 30), date(2026, 12, 6))]
    assert uncovered_ranges(date(2026, 11, 29), date(2026, 12, 5), legacy) == [(date(2026, 11, 29), date(2026, 11, 29))]
    assert uncovered_ranges(date(2026, 12, 6), date(2026, 12, 12), legacy) == [(date(2026, 12, 7), date(2026, 12, 12))]
    assert uncovered_ranges(date(2026, 12, 13), date(2026, 12, 19), legacy) == [(date(2026, 12, 13), date(2026, 12, 19))]
    assert uncovered_ranges(date(2026, 12, 13), date(2026, 12, 19), [(date(2026, 12, 13), date(2026, 12, 19))]) == []


def test_plan_periods_no_existing():
    plan = plan_weekly_periods(SUN, date(2026, 12, 3), 2)
    assert plan == [(date(2026, 11, 29), date(2026, 12, 5)), (date(2026, 12, 6), date(2026, 12, 12))]


def test_paydays_match_nfm_calendar():
    cyc = cycles_with_payday_in(date(2026, 1, 3), 6, date(2026, 1, 1), date(2026, 12, 31))
    assert len(cyc) == 26
    assert cyc[0].payday == date(2026, 1, 9) and cyc[0].start == date(2025, 12, 21)
    assert cyc[-1].payday == date(2026, 12, 25)
    assert all(c.payday.weekday() == 4 for c in cyc)  # Fridays
    cur = cycle_containing(date(2026, 1, 3), 6, date(2026, 12, 3))
    assert (cur.start, cur.end, cur.payday) == (date(2026, 11, 22), date(2026, 12, 5), date(2026, 12, 11))


def test_standard_holidays_2026():
    days = [d for d, _ in nfm_standard_holidays(2026)]
    assert days == [date(2026, 1, 1), date(2026, 5, 25), date(2026, 7, 4), date(2026, 9, 7),
                    date(2026, 11, 26), date(2026, 11, 27), date(2026, 12, 25)]


# ---------------------------------------------------------------------------- balance math
def test_service_years_and_days():
    r = nfm_rules()
    assert service_years(date(2020, 7, 9), date(2026, 7, 8)) == 5
    assert service_years(date(2020, 7, 9), date(2026, 7, 9)) == 6
    assert days_for(r, 0) == 9 and days_for(r, 3) == 10 and days_for(r, 6) == 13
    assert days_for(r, 12) == 17 + 2  # past the table: +1 per year


def test_matches_desktop_widget_numbers():
    """Same inputs as the NFM Time Off desktop widget on 2026-12-03."""
    approved = [(date(2026, 1, 1), "holiday", 8), (date(2026, 5, 25), "holiday", 8), (date(2026, 7, 4), "holiday", 8),
                (date(2026, 7, 9), "sick", 4), (date(2026, 7, 21), "personal", 10), (date(2026, 9, 7), "holiday", 8),
                (date(2026, 10, 14), "personal", 8), (date(2026, 10, 15), "personal", 8),
                (date(2026, 10, 16), "personal", 8), (date(2026, 11, 26), "holiday", 8),
                (date(2026, 11, 27), "holiday", 8)]
    inp = Inputs(
        rules=nfm_rules(), emp=Emp(date(2020, 7, 9), "A", True),
        adjustments=[Adj("personal", "set", date(2026, 11, 24), 25.28), Adj("sick", "set", date(2026, 11, 24), 24.51)],
        entries=[Entry(d, t, h, "approved") for d, t, h in approved],
        holidays=nfm_standard_holidays(2026),
    )
    b = compute(inp, date(2026, 12, 3))
    assert b["personal"]["available"] == 28.05
    assert b["sick"]["available"] == 25.74
    assert b["personal"]["used_ytd"] == 34 and b["sick"]["used_ytd"] == 4
    assert b["holiday"]["used_hours"] == 48 and b["holiday"]["left_days"] == 1
    assert b["next_payday"] == "2026-12-11"
    assert b["carryover_rule"]["payout_pct"] == 100 and b["carryover_rule"]["use_by"] == "2027-03-31"


def test_only_approved_time_off_counts():
    entries = [Entry(date(2026, 3, 2), "personal", 8, "approved"),
               Entry(date(2026, 3, 3), "personal", 8, "submitted"),
               Entry(date(2026, 3, 4), "sick", 4, "draft")]
    b = compute(Inputs(rules=nfm_rules(), emp=Emp(date(2020, 7, 9), "A", True), entries=entries), date(2026, 3, 31))
    earned = 6 * (12 - 4) * 8 / 26  # 6 paydays Jan 9 .. Mar 20; 5 completed years -> 12 days
    assert b["personal"]["available"] == round(earned - 8, 2)
    assert b["personal"]["pending"] == 8
    assert b["personal"]["available_after_pending"] == round(earned - 16, 2)
    assert b["sick"]["pending"] == 4
    assert [h["counted"] for h in b["history"]] == [False, False, True]


def test_adjust_and_set():
    adjs = [Adj("sick", "set", date(2026, 6, 1), 10.0), Adj("sick", "adjust", date(2026, 7, 25), 1.25, "restore")]
    entries = [Entry(date(2026, 5, 1), "sick", 8, "approved"),   # before the set date: already in the set value
               Entry(date(2026, 7, 9), "sick", 4, "approved")]
    b = compute(Inputs(rules=nfm_rules(), emp=Emp(date(2020, 7, 9), "A", True), adjustments=adjs, entries=entries),
                date(2026, 7, 31))
    # paydays after Jun 1 through Jul 31: Jun 12, Jun 26, Jul 10, Jul 24 = 4 x 32/26
    assert b["sick"]["available"] == round(10 + 4 * 32 / 26 - 4 + 1.25, 2)
    assert b["sick"]["base"]["kind"] == "set"


def test_new_hire_waits_90_days_and_part_time_earns_nothing():
    r = nfm_rules()
    new = compute(Inputs(rules=r, emp=Emp(date(2026, 3, 1), "A", True)), date(2026, 5, 31))
    assert new["personal"]["available"] == 0  # cycles before May 30 don't count
    assert {c["status"] for c in new["cycles"] if c["payday"] <= "2026-05-31"} == {"waiting_period"}
    pt = compute(Inputs(rules=r, emp=Emp(date(2020, 1, 1), "A", False)), date(2026, 6, 30))
    assert pt["personal"]["available"] == 0 and pt["sick"]["available"] == 0
    assert any("not eligible" in w for w in pt["warnings"])


def test_minimum_hours_per_cycle():
    r = nfm_rules(min_cycle_hours=80, tracking_start=date(2026, 1, 1))
    emp = Emp(date(2020, 7, 9), "A", True)
    # cycle Jan 4 - Jan 17 (payday Jan 23): 80 approved hours; cycle Jan 18 - 31 (payday Feb 6): 40 hours
    hours = {date(2026, 1, 4) + timedelta(days=i): 8.0 for i in range(14) if (date(2026, 1, 4) + timedelta(days=i)).weekday() < 5}
    hours.update({date(2026, 1, 19) + timedelta(days=i): 8.0 for i in range(5)})
    b = compute(Inputs(rules=r, emp=emp, approved_hours_by_day=hours), date(2026, 2, 6))
    st = {c["payday"]: c["status"] for c in b["cycles"]}
    assert st["2026-01-23"] == "credited"
    assert st["2026-02-06"] == "below_minimum"
    # Jan 9 cycle started Dec 21, before tracking began: not checked
    assert st["2026-01-09"] == "credited"
    b2 = compute(Inputs(rules=r, emp=emp, approved_hours_by_day=hours, unapproved_days={date(2026, 1, 26)}),
                 date(2026, 2, 6))
    assert {c["payday"]: c["status"] for c in b2["cycles"]}["2026-02-06"] == "waiting_approval"


def test_personal_carryover_expires_after_90_days():
    r = nfm_rules()
    emp = Emp(date(2020, 7, 9), "A", True)
    adjs = [Adj("personal", "set", date(2025, 12, 31), 20.0)]
    entries = [Entry(date(2026, 2, 2), "personal", 8, "approved")]
    before = compute(Inputs(rules=r, emp=emp, adjustments=adjs, entries=entries), date(2026, 3, 31))
    after = compute(Inputs(rules=r, emp=emp, adjustments=adjs, entries=entries), date(2026, 4, 1))
    c = before["personal"]["carryover"]
    assert c["hours"] == 20 and c["used"] == 8 and c["remaining"] == 12 and c["payout_pct"] == 100
    assert after["personal"]["carryover"]["expired"] == 12
    assert round(before["personal"]["available"] - after["personal"]["available"], 2) == 12  # no payday Mar 31-Apr 1


def test_carryover_forfeited_under_three_years():
    emp = Emp(date(2024, 6, 1), "A", True)  # 1 completed year at Dec 31 2025
    adjs = [Adj("personal", "set", date(2025, 12, 31), 16.0)]
    b = compute(Inputs(rules=nfm_rules(), emp=emp, adjustments=adjs), date(2026, 1, 2))
    assert b["personal"]["carryover"]["hours"] == 0 and b["personal"]["carryover"]["forfeited_dec31"] == 16


# ---------------------------------------------------------------------------- API
@pytest.fixture
def _ctx():
    return {}


def _hdr(emp: Employee) -> dict:
    return {"Authorization": f"Bearer {create_access_token(data={'sub': str(emp.id), 'email': emp.email})}"}


@pytest_asyncio.fixture(autouse=True)
async def seed(db_session: AsyncSession, _ctx: dict):
    co = Company(name="NFM Test", slug="nfm-test", is_active=True)
    other = Company(name="Other Co", slug="other-co", is_active=True)
    db_session.add_all([co, other])
    await db_session.flush()

    def mk(email, company, **kw):
        return Employee(company_id=company.id, email=email, password_hash=get_password_hash("pass"),
                        first_name=email.split("@")[0].title(), last_name="Tester", hire_date=date(2020, 7, 9),
                        pay_period_group="A", is_active=True, **kw)

    admin, mgr, emp, emp2, outsider = (mk("admin@t.com", co, is_admin=True), mk("mgr@t.com", co, is_manager=True),
                                       mk("emp@t.com", co), mk("emp2@t.com", co), mk("out@t.com", other, is_admin=True))
    db_session.add_all([admin, mgr, emp, emp2, outsider])
    await db_session.flush()

    # an approved and a submitted week with time off for emp
    for start, st, pto in ((date(2026, 11, 8), "approved", (date(2026, 11, 10), "personal", 8)),
                           (date(2026, 11, 15), "submitted", (date(2026, 11, 17), "sick", 4))):
        pp = PayPeriod(company_id=co.id, period_group="A", start_date=start, end_date=start + timedelta(days=6), status="open")
        db_session.add(pp)
        await db_session.flush()
        ts = Timesheet(company_id=co.id, employee_id=emp.id, pay_period_id=pp.id, status=st)
        db_session.add(ts)
        await db_session.flush()
        db_session.add(PTOEntry(timesheet_id=ts.id, pto_date=pto[0], pto_type=pto[1], hours=pto[2]))
        db_session.add(TimeEntry(timesheet_id=ts.id, work_date=start + timedelta(days=1), work_mode="remote",
                                 hours=8, description="work"))
    await db_session.commit()
    _ctx.update(admin=_hdr(admin), mgr=_hdr(mgr), emp=_hdr(emp), emp2=_hdr(emp2), out=_hdr(outsider),
                emp_id=str(emp.id), emp2_id=str(emp2.id))


@pytest.mark.asyncio
async def test_policy_defaults_then_admin_sets_it(client: AsyncClient, _ctx: dict):
    r = await client.get("/api/pto/policy", headers=_ctx["emp"])
    assert r.status_code == 200 and r.json()["configured"] is False and r.json()["week_start_day"] == 6
    r = await client.put("/api/pto/policy", json=NFM_POLICY, headers=_ctx["emp"])
    assert r.status_code == 403
    r = await client.put("/api/pto/policy", json=NFM_POLICY, headers=_ctx["admin"])
    assert r.status_code == 200, r.text
    assert r.json()["configured"] is True and r.json()["week_start_day"] == 6
    bad = dict(NFM_POLICY, cycle_anchor_end_a="2026-01-04")  # a Sunday is not the last day of a Sun-Sat week
    assert (await client.put("/api/pto/policy", json=bad, headers=_ctx["admin"])).status_code == 422


@pytest.mark.asyncio
async def test_balance_counts_only_approved(client: AsyncClient, _ctx: dict):
    await client.put("/api/pto/policy", json=NFM_POLICY, headers=_ctx["admin"])
    r = await client.get("/api/pto/balance", params={"as_of": "2026-11-30"}, headers=_ctx["emp"])
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["personal"]["used_ytd"] == 8      # approved week
    assert b["sick"]["used_ytd"] == 0          # submitted week: pending only
    assert b["sick"]["pending"] == 4
    assert b["employee"]["email"] == "emp@t.com"


@pytest.mark.asyncio
async def test_balance_access_rules(client: AsyncClient, _ctx: dict):
    # employees can't see each other; managers can see anyone in their company; other companies can't
    assert (await client.get("/api/pto/balance", params={"employee_id": _ctx["emp_id"]}, headers=_ctx["emp2"])).status_code == 403
    assert (await client.get("/api/pto/balance", params={"employee_id": _ctx["emp_id"]}, headers=_ctx["mgr"])).status_code == 200
    assert (await client.get("/api/pto/balance", params={"employee_id": _ctx["emp_id"]}, headers=_ctx["out"])).status_code == 404
    assert (await client.get("/api/pto/balances", headers=_ctx["emp"])).status_code == 403
    rows = (await client.get("/api/pto/balances", headers=_ctx["mgr"])).json()
    assert {x["email"] for x in rows} == {"admin@t.com", "mgr@t.com", "emp@t.com", "emp2@t.com"}


@pytest.mark.asyncio
async def test_adjustments(client: AsyncClient, _ctx: dict):
    body = {"employee_id": _ctx["emp_id"], "bucket": "sick", "kind": "set", "effective_date": "2026-11-24",
            "hours": 24.51, "reason": "Official balance from payroll"}
    assert (await client.post("/api/pto/adjustments", json=body, headers=_ctx["mgr"])).status_code == 403
    r = await client.post("/api/pto/adjustments", json=body, headers=_ctx["admin"])
    assert r.status_code == 201, r.text
    assert r.json()["created_by_name"] == "Admin Tester"
    b = (await client.get("/api/pto/balance", params={"as_of": "2026-11-25"}, headers=_ctx["emp"])).json()
    assert b["sick"]["available"] == 24.51 and b["sick"]["base"]["kind"] == "set"
    lst = (await client.get("/api/pto/adjustments", headers=_ctx["emp"])).json()
    assert len(lst) == 1
    assert (await client.get("/api/pto/adjustments", params={"employee_id": _ctx["emp_id"]}, headers=_ctx["emp2"])).status_code == 403
    r = await client.delete(f"/api/pto/adjustments/{lst[0]['id']}", headers=_ctx["out"])
    assert r.status_code == 404  # other company
    r = await client.delete(f"/api/pto/adjustments/{lst[0]['id']}", headers=_ctx["admin"])
    assert r.status_code == 204
    neg = dict(body, hours=-1)
    assert (await client.post("/api/pto/adjustments", json=neg, headers=_ctx["admin"])).status_code == 400


@pytest.mark.asyncio
async def test_holidays(client: AsyncClient, _ctx: dict):
    r = await client.post("/api/pto/holidays/standard", params={"year": 2026}, headers=_ctx["admin"])
    assert r.status_code == 200 and len(r.json()) == 7
    again = await client.post("/api/pto/holidays/standard", params={"year": 2026}, headers=_ctx["admin"])
    assert again.json() == []
    dup = await client.post("/api/pto/holidays", json={"holiday_date": "2026-12-25", "name": "X"}, headers=_ctx["admin"])
    assert dup.status_code == 409
    lst = (await client.get("/api/pto/holidays", params={"year": 2026}, headers=_ctx["emp"])).json()
    assert len(lst) == 7
    assert (await client.get("/api/pto/holidays", params={"year": 2026}, headers=_ctx["out"])).json() == []
    assert (await client.delete(f"/api/pto/holidays/{lst[0]['id']}", headers=_ctx["emp"])).status_code == 403
    assert (await client.delete(f"/api/pto/holidays/{lst[0]['id']}", headers=_ctx["admin"])).status_code == 204


@pytest.mark.asyncio
async def test_pay_periods_follow_policy_week_start(client: AsyncClient, _ctx: dict):
    # without a policy: Sunday (default)
    r = await client.post("/api/pay-periods/generate", params={"start_date": "2026-11-30", "weeks": 1}, headers=_ctx["admin"])
    assert r.status_code == 400 and "Sunday" in r.json()["detail"]
    # a policy can pick another day, e.g. Monday
    r = await client.put("/api/pto/policy", json=dict(NFM_POLICY, week_start_day=0, cycle_anchor_end_a="2026-01-04",
                                                       cycle_anchor_end_b="2026-01-11"), headers=_ctx["admin"])
    assert r.status_code == 200, r.text
    r = await client.post("/api/pay-periods/generate", params={"start_date": "2026-11-29", "weeks": 1}, headers=_ctx["admin"])
    assert r.status_code == 400 and "Monday" in r.json()["detail"]
    await client.put("/api/pto/policy", json=NFM_POLICY, headers=_ctx["admin"])
    r = await client.post("/api/pay-periods/generate", params={"start_date": "2026-11-30", "weeks": 1}, headers=_ctx["admin"])
    assert r.status_code == 400 and "Sunday" in r.json()["detail"]
    r = await client.post("/api/pay-periods/generate", params={"start_date": "2026-11-29", "weeks": 2}, headers=_ctx["admin"])
    assert r.status_code == 200, r.text
    assert [(p["start_date"], p["end_date"]) for p in r.json()] == [("2026-11-29", "2026-12-05"), ("2026-12-06", "2026-12-12")]
    # a manual period that overlaps is refused
    r = await client.post("/api/pay-periods", json={"period_group": "A", "start_date": "2026-12-06", "end_date": "2026-12-12"},
                          headers=_ctx["admin"])
    assert r.status_code == 409


@pytest.mark.asyncio
async def test_generate_bridges_legacy_monday_week(client: AsyncClient, _ctx: dict, db_session: AsyncSession):
    # seeded legacy-style week Nov 15 (Sun) ... ; add a Mon-Sun week Nov 30 - Dec 6 for group B
    co_id = (await client.get("/api/pto/policy", headers=_ctx["admin"])).json()["company_id"]
    from uuid import UUID
    db_session.add(PayPeriod(company_id=UUID(co_id), period_group="B", start_date=date(2026, 11, 30),
                             end_date=date(2026, 12, 6), status="open"))
    await db_session.commit()
    await client.put("/api/pto/policy", json=NFM_POLICY, headers=_ctx["admin"])
    r = await client.post("/api/pay-periods/generate", params={"start_date": "2026-11-29", "weeks": 2, "period_group": "B"},
                          headers=_ctx["admin"])
    assert r.status_code == 200, r.text
    # Nov 29 alone (before the legacy week), then the Dec 7-12 bridge; nothing overlaps Nov 30 - Dec 6
    assert [(p["start_date"], p["end_date"]) for p in r.json()] == [("2026-11-29", "2026-11-29"), ("2026-12-07", "2026-12-12")]


@pytest.mark.asyncio
async def test_detail_report_weeks_follow_company_week_start(client: AsyncClient, _ctx: dict):
    params = {"start_date": "2026-11-01", "end_date": "2026-11-30"}
    # no policy: Sun-Sat weeks, keyed by the Sunday
    r = await client.get("/api/reports/my-time-detail", params=params, headers=_ctx["emp"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["week_start_day"] == 6
    assert body["weekly_totals"][_ctx["emp_id"]] == {"2026-11-08": 16.0, "2026-11-15": 12.0}
    csv = (await client.get("/api/reports/my-time-detail", params=dict(params, format="csv"), headers=_ctx["emp"])).text
    assert "Weekly Total (week of 2026-11-08)" in csv
    # a Monday-start policy moves the subtotals to Mon-Sun weeks
    r = await client.put("/api/pto/policy", json=dict(NFM_POLICY, week_start_day=0, cycle_anchor_end_a="2026-01-04"),
                         headers=_ctx["admin"])
    assert r.status_code == 200, r.text
    body = (await client.get("/api/reports/my-time-detail", params=params, headers=_ctx["emp"])).json()
    assert body["week_start_day"] == 0
    assert body["weekly_totals"][_ctx["emp_id"]] == {"2026-11-09": 16.0, "2026-11-16": 12.0}
