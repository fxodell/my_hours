# PTO policy notes (time-off balances, ADR-012)

Sources:
- NFM PTO Overview, PTO Personal/Vacation Days RV1 (Douglas Asch, 12/22/2021)
- NFM PTO Holiday and PTO Sick Days, updated versions (Douglas Asch, 1/30/2024)
- Days-per-year table payroll has used (9, 9, 10, 11, 12, 13, 14 ... days by completed service years)

Everything below is a setting on the Rules tab (Time Off - Team) unless marked "not built". The work week,
pay cycle and payday are on Administration > Work Week.
Items marked CONFIRM need an answer from payroll before real balances are loaded.

## How the rules were built

1. Earning: personal + sick time is credited on each payday (26 per year). One payday adds
   1/26 of the year's days x 8 hours. Sick is a fixed 4 days of that; the rest is personal.
2. Days per year come from the payroll table by completed service years. Past the last year in
   the table, one day is added per year.
3. Only time off on APPROVED timesheets is taken off the balance. Draft and submitted time off
   shows as pending.
4. Sick time does not carry over.
5. Unused personal time carries over by completed years at Dec 31 (3+ years: 50% payout tier,
   5+ years: 100% payout tier). It must be used in the first 90 days of the new year, or it
   expires. A payout is recorded by an admin as an "adjust" entry.
6. Holidays are a separate bucket: the company holiday list (7 days). They are not taken from
   personal time.
7. New hires earn nothing for pay cycles that start in their first 90 days.
8. Part-time and temporary employees do not earn time off (the "Earns time off" box on the
   employee).
9. Official balances from payroll are entered as "set" adjustments. The balance counts forward
   from that date.

## To confirm with payroll

1. CONFIRM - accrual rate. The Overview says 3.07 hours per two-week cycle, with at most 5
   personal + 4 sick days a year. 3.07 x 26 = 79.8 hours (about 10 days), while 9 days is
   72 hours (2.77 per cycle). Built: the payroll table (9 days = 2.77 h per cycle in years 1-2).
2. CONFIRM - extra anniversary days. The policy says each extra day from year 3 on is "added ...
   without having to accrue those hours" (a lump sum on the anniversary). Built: the higher yearly
   total is earned per payday from the anniversary on, which matches the payroll table.
3. CONFIRM - carryover tiers. The section headings say "3-5 years" and "5 years plus", but the
   text says "after the completion of your 4th year" (50%) and "6th year" (100%). Built: 3 and 5
   (the headings). Change on the Rules tab if the text is meant.
4. CONFIRM - 80-hour minimum. The Overview says time off is earned per "complete two week pay
   cycle of a minimum of 80 hours". Built but OFF by default. When it's on, a cycle needs 80
   approved hours (work + PTO + holiday), checked only from the "Check the minimum from" date.
5. Not built - supervisors and managers with 1-3 years may carry personal time over (90 days).
   Handle case by case with an adjustment.
6. Not built - new hires can't use PTO, or be paid for holidays, in the first 90 days. The app
   only stops them from earning. Approvers catch the rest.
7. Not built - half-day (4 h) / full-day (8 h) increments. The Add PTO form allows 1-8 hours.
   Employees on 10-hour days need two entries for a full day off.
8. Negative balances are allowed, with a warning (sick time beyond the balance can be approved
   by a supervisor; 3+ year employees can get an advance).
9. Holiday text: "If the employee wants to be paid for Holiday PTO hours ... it will have to come
   out of their Personal/Vacation PTO days" is unclear next to "NFM will provide 7 Holiday PTO
   days". Built: holidays are a separate free bucket.
10. Holidays on a weekend (July 4, 2026 was a Saturday) are not moved to a weekday. Admins can
    edit the holiday list for the year.
