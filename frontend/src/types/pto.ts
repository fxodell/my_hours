export type PTOBucket = 'personal' | 'sick'

export interface PTOBalanceBase {
  kind: 'set' | 'start_of_year' | 'carryover'
  date: string
  hours: number
  reason: string
}

export interface PTOCarryover {
  hours: number
  forfeited_dec31: number
  use_by: string
  payout_pct: number
  used: number
  expired: number
  remaining: number
}

export interface PTOBucketBalance {
  available: number
  pending: number
  available_after_pending: number
  used_ytd: number
  scheduled: number
  earned_ytd: number
  future_this_year: number
  year_end: number
  base: PTOBalanceBase
  carryover: PTOCarryover | null
}

export interface PTOCycle {
  start: string
  end: string
  payday: string
  status: 'credited' | 'future' | 'not_eligible' | 'waiting_period' | 'below_minimum' | 'waiting_approval'
  personal: number
  sick: number
}

export interface PTOHistoryItem {
  id: string | null
  timesheet_id: string | null
  date: string
  type: 'personal' | 'sick' | 'holiday' | 'other'
  hours: number
  status: 'draft' | 'submitted' | 'approved' | 'rejected'
  counted: boolean
  notes: string | null
}

export interface PTOBalance {
  as_of: string
  year: number
  policy_configured: boolean
  hours_per_day: number
  pto_eligible: boolean
  service_years: number
  hire_date: string
  pay_group: string
  personal: PTOBucketBalance
  sick: PTOBucketBalance
  holiday: {
    total_days: number
    used_hours: number
    left_days: number
    list: { date: string; name: string; past: boolean }[]
  }
  rate: { personal_per_cycle: number; sick_per_cycle: number; days_per_year: number; sick_days_per_year: number }
  current_cycle: { start: string; end: string; payday: string }
  next_payday: string | null
  cycles: PTOCycle[]
  carryover_rule: { service_years_at_year_end: number; carries_over: boolean; payout_pct: number; use_by: string | null }
  history: PTOHistoryItem[]
  warnings: string[]
  employee: { id: string; name: string; email: string }
}

export interface PTOBalanceRow {
  employee_id: string
  name: string
  email: string
  hire_date: string
  pay_group: string
  service_years: number
  pto_eligible: boolean
  personal: { available: number; pending: number; used_ytd: number; year_end: number }
  sick: { available: number; pending: number; used_ytd: number; year_end: number }
  holiday: { used_hours: number; left_days: number }
  base_personal: PTOBalanceBase
  base_sick: PTOBalanceBase
  warnings: string[]
}

export interface CarryoverTier {
  min_years: number
  payout_pct: number
}

export interface PayPolicy {
  configured: boolean
  company_id: string
  week_start_day: number
  cycle_anchor_end_a: string
  cycle_anchor_end_b: string | null
  payday_offset_days: number
  hours_per_day: number
  sick_days_per_year: number
  days_by_service_year: Record<string, number>
  new_hire_wait_days: number
  min_cycle_hours: number | null
  tracking_start_date: string | null
  carryover_tiers: CarryoverTier[]
  carryover_use_days: number
}

export type PayPolicyUpdate = Omit<PayPolicy, 'configured' | 'company_id'>

export interface CompanyHoliday {
  id: string
  company_id: string
  holiday_date: string
  name: string
}

export interface PTOAdjustment {
  id: string
  employee_id: string
  bucket: PTOBucket
  kind: 'set' | 'adjust'
  effective_date: string
  hours: number
  reason: string
  created_by: string | null
  created_by_name: string | null
  created_at: string
}

export interface PTOAdjustmentCreate {
  employee_id: string
  bucket: PTOBucket
  kind: 'set' | 'adjust'
  effective_date: string
  hours: number
  reason: string
}
