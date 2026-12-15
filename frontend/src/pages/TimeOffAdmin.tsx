import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { format, parseISO } from 'date-fns'
import { useAuth } from '../contexts/AuthContext'
import { useCompany } from '../contexts/CompanyContext'
import * as api from '../services/api'
import type { PayPolicyUpdate, PTOAdjustmentCreate, PTOBalanceRow } from '../types/pto'
import { hrs } from './TimeOff'

type Tab = 'balances' | 'holidays' | 'policy'
const NFM_STANDARD: PayPolicyUpdate = {
  week_start_day: 6,
  cycle_anchor_end_a: '2026-01-03',
  cycle_anchor_end_b: null,
  payday_offset_days: 6,
  hours_per_day: 8,
  sick_days_per_year: 4,
  days_by_service_year: { '1': 9, '2': 9, '3': 10, '4': 11, '5': 12, '6': 13, '7': 14, '8': 15, '9': 16, '10': 17 },
  new_hire_wait_days: 90,
  min_cycle_hours: null,
  tracking_start_date: null,
  carryover_tiers: [{ min_years: 3, payout_pct: 50 }, { min_years: 5, payout_pct: 100 }],
  carryover_use_days: 90,
}

function errMsg(e: unknown) {
  return e instanceof Error ? e.message : 'Something went wrong'
}

// ---------------------------------------------------------------------------- balances
function AdjustPanel({ row, onClose }: { row: PTOBalanceRow; onClose: () => void }) {
  const qc = useQueryClient()
  const [form, setForm] = useState<PTOAdjustmentCreate>({
    employee_id: row.employee_id, bucket: 'personal', kind: 'set',
    effective_date: format(new Date(), 'yyyy-MM-dd'), hours: 0, reason: '',
  })
  const [error, setError] = useState('')
  const { data: list } = useQuery({
    queryKey: ['ptoAdjustments', row.employee_id],
    queryFn: () => api.getPTOAdjustments(row.employee_id),
  })
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['ptoAdjustments'] })
    qc.invalidateQueries({ queryKey: ['ptoBalances'] })
    qc.invalidateQueries({ queryKey: ['ptoBalance'] })
  }
  const add = useMutation({
    mutationFn: () => api.addPTOAdjustment(form),
    onSuccess: () => { refresh(); setForm({ ...form, hours: 0, reason: '' }); setError('') },
    onError: (e) => setError(errMsg(e)),
  })
  const del = useMutation({ mutationFn: api.deletePTOAdjustment, onSuccess: refresh, onError: (e) => setError(errMsg(e)) })

  return (
    <div className="bg-gray-50 border border-gray-200 rounded-lg p-3 space-y-3">
      <div className="flex justify-between items-center">
        <h4 className="font-medium text-gray-900">Change {row.name}&apos;s balance</h4>
        <button onClick={onClose} className="text-sm text-gray-500 hover:text-gray-700">Close</button>
      </div>
      {error && <p className="text-sm text-red-600">{error}</p>}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
        <div>
          <label className="label">Type</label>
          <select className="input" value={form.bucket}
            onChange={(e) => setForm({ ...form, bucket: e.target.value as PTOAdjustmentCreate['bucket'] })}>
            <option value="personal">Personal</option>
            <option value="sick">Sick</option>
          </select>
        </div>
        <div>
          <label className="label">Change</label>
          <select className="input" value={form.kind}
            onChange={(e) => setForm({ ...form, kind: e.target.value as PTOAdjustmentCreate['kind'] })}>
            <option value="set">Set balance to</option>
            <option value="adjust">Add / subtract</option>
          </select>
        </div>
        <div>
          <label className="label">Hours</label>
          <input type="number" step="0.01" className="input" value={form.hours}
            onChange={(e) => setForm({ ...form, hours: Number(e.target.value) })} />
        </div>
        <div>
          <label className="label">As of</label>
          <input type="date" className="input" value={form.effective_date}
            onChange={(e) => setForm({ ...form, effective_date: e.target.value })} />
        </div>
      </div>
      <div>
        <label className="label">Reason</label>
        <input className="input" placeholder="e.g. Official balance from payroll" value={form.reason}
          onChange={(e) => setForm({ ...form, reason: e.target.value })} />
      </div>
      <p className="text-xs text-gray-500">
        &quot;Set balance to&quot; replaces the balance at the end of that day; earning and approved time off count from there.
        &quot;Add / subtract&quot; is for corrections and payouts (use a negative number to subtract).
      </p>
      <button className="btn-primary text-sm" disabled={add.isPending || form.reason.trim().length < 3}
        onClick={() => add.mutate()}>
        {add.isPending ? 'Saving...' : 'Save change'}
      </button>
      {list && list.length > 0 && (
        <ul className="divide-y divide-gray-200 text-sm">
          {list.map((a) => (
            <li key={a.id} className="py-2 flex justify-between gap-2">
              <span>
                {format(parseISO(a.effective_date), 'MMM d, yyyy')}: {a.bucket}{' '}
                {a.kind === 'set' ? `set to ${hrs(Number(a.hours))}` : `${Number(a.hours) >= 0 ? '+' : ''}${hrs(Number(a.hours))}`}
                <span className="text-gray-500"> · {a.reason}</span>
              </span>
              <button className="text-red-600 hover:text-red-800 shrink-0" onClick={() => del.mutate(a.id)}>Delete</button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function Balances({ isAdmin }: { isAdmin: boolean }) {
  const { companyParam } = useCompany()
  const [open, setOpen] = useState<string | null>(null)
  const { data: rows, isLoading, error } = useQuery({
    queryKey: ['ptoBalances', companyParam],
    queryFn: () => api.getPTOBalances({ company_id: companyParam }),
  })
  if (isLoading) return <p className="text-gray-500">Loading...</p>
  if (error) return <p className="text-red-600">{errMsg(error)}</p>
  return (
    <div className="space-y-3">
      <p className="text-sm text-gray-500">
        Balances today. Pending = time off on timesheets not approved yet (not taken off the balance).
      </p>
      {rows?.map((r) => (
        <div key={r.employee_id} className="card p-3 space-y-2">
          <div className="flex justify-between items-start gap-2">
            <div>
              <Link to={`/time-off?employee=${r.employee_id}`} className="font-medium text-primary-700 hover:underline">{r.name}</Link>
              <p className="text-xs text-gray-500">
                Hired {format(parseISO(r.hire_date), 'MMM d, yyyy')} · {r.service_years} yrs · group {r.pay_group}
                {!r.pto_eligible && ' · not eligible'}
              </p>
            </div>
            {isAdmin && (
              <button className="btn-secondary text-xs" onClick={() => setOpen(open === r.employee_id ? null : r.employee_id)}>
                Adjust
              </button>
            )}
          </div>
          <div className="grid grid-cols-3 gap-2 text-sm">
            <div>
              <p className="text-gray-500 text-xs">Personal</p>
              <p className={`font-semibold ${r.personal.available < 0 ? 'text-red-600' : ''}`}>{hrs(r.personal.available)}</p>
              {r.personal.pending > 0 && <p className="text-xs text-yellow-700">{hrs(r.personal.pending)} pending</p>}
            </div>
            <div>
              <p className="text-gray-500 text-xs">Sick</p>
              <p className={`font-semibold ${r.sick.available < 0 ? 'text-red-600' : ''}`}>{hrs(r.sick.available)}</p>
              {r.sick.pending > 0 && <p className="text-xs text-yellow-700">{hrs(r.sick.pending)} pending</p>}
            </div>
            <div>
              <p className="text-gray-500 text-xs">Holidays left</p>
              <p className="font-semibold">{r.holiday.left_days}</p>
            </div>
          </div>
          {r.base_personal.kind === 'start_of_year' && r.pto_eligible && (
            <p className="text-xs text-amber-700">No starting balance entered yet; counting from Jan 1 at 0.</p>
          )}
          {open === r.employee_id && <AdjustPanel row={r} onClose={() => setOpen(null)} />}
        </div>
      ))}
    </div>
  )
}

// ---------------------------------------------------------------------------- holidays
function Holidays({ isAdmin }: { isAdmin: boolean }) {
  const qc = useQueryClient()
  const { companyParam } = useCompany()
  const [year, setYear] = useState(new Date().getFullYear())
  const [form, setForm] = useState({ holiday_date: '', name: '' })
  const [error, setError] = useState('')
  const { data: list } = useQuery({
    queryKey: ['holidays', year, companyParam],
    queryFn: () => api.getHolidays(year, companyParam),
  })
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['holidays'] })
    qc.invalidateQueries({ queryKey: ['ptoBalances'] })
    qc.invalidateQueries({ queryKey: ['ptoBalance'] })
    setError('')
  }
  const std = useMutation({ mutationFn: () => api.addStandardHolidays(year, companyParam), onSuccess: refresh, onError: (e) => setError(errMsg(e)) })
  const add = useMutation({
    mutationFn: () => api.addHoliday(form, companyParam),
    onSuccess: () => { refresh(); setForm({ holiday_date: '', name: '' }) },
    onError: (e) => setError(errMsg(e)),
  })
  const del = useMutation({ mutationFn: api.deleteHoliday, onSuccess: refresh, onError: (e) => setError(errMsg(e)) })

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2">
        <button className="btn-secondary text-sm" onClick={() => setYear(year - 1)}>&larr;</button>
        <span className="font-semibold w-16 text-center">{year}</span>
        <button className="btn-secondary text-sm" onClick={() => setYear(year + 1)}>&rarr;</button>
        {isAdmin && (
          <button className="btn-primary text-sm ml-auto" disabled={std.isPending} onClick={() => std.mutate()}>
            Add NFM standard holidays
          </button>
        )}
      </div>
      {error && <p className="text-sm text-red-600">{error}</p>}
      <div className="card divide-y divide-gray-100">
        {list?.length === 0 && <p className="p-3 text-sm text-gray-500">No holidays for {year}.</p>}
        {list?.map((h) => (
          <div key={h.id} className="p-3 flex justify-between items-center text-sm">
            <span>{h.name}</span>
            <span className="flex items-center gap-3">
              <span className="tabular-nums text-gray-600">{format(parseISO(h.holiday_date), 'EEE, MMM d')}</span>
              {isAdmin && <button className="text-red-600 hover:text-red-800" onClick={() => del.mutate(h.id)}>Delete</button>}
            </span>
          </div>
        ))}
      </div>
      {isAdmin && (
        <div className="card p-3 grid grid-cols-1 md:grid-cols-3 gap-2 items-end">
          <div>
            <label className="label">Date</label>
            <input type="date" className="input" value={form.holiday_date}
              onChange={(e) => setForm({ ...form, holiday_date: e.target.value })} />
          </div>
          <div>
            <label className="label">Name</label>
            <input className="input" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
          </div>
          <button className="btn-secondary" disabled={!form.holiday_date || !form.name || add.isPending}
            onClick={() => add.mutate()}>Add holiday</button>
        </div>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------- policy
function Policy({ isAdmin }: { isAdmin: boolean }) {
  const qc = useQueryClient()
  const { companyParam } = useCompany()
  const { data: policy } = useQuery({ queryKey: ['payPolicy', companyParam], queryFn: () => api.getPayPolicy(companyParam) })
  const [form, setForm] = useState<PayPolicyUpdate | null>(null)
  const [daysText, setDaysText] = useState('')
  const [tiersText, setTiersText] = useState('')
  const [msg, setMsg] = useState('')
  const [error, setError] = useState('')

  const load = (p: PayPolicyUpdate) => {
    setForm({ ...p })
    setDaysText(Object.entries(p.days_by_service_year).map(([k, v]) => `${k}:${v}`).join(', '))
    setTiersText(p.carryover_tiers.map((t) => `${t.min_years}:${t.payout_pct}`).join(', '))
  }
  useEffect(() => {
    if (policy && !form) {
      const { configured: _c, company_id: _id, ...rest } = policy
      load(rest)
    }
  }, [policy, form])

  const save = useMutation({
    mutationFn: (data: PayPolicyUpdate) => api.updatePayPolicy(data, companyParam),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['payPolicy'] })
      qc.invalidateQueries({ queryKey: ['ptoBalances'] })
      qc.invalidateQueries({ queryKey: ['ptoBalance'] })
      setMsg('Saved.')
      setError('')
    },
    onError: (e) => { setError(errMsg(e)); setMsg('') },
  })

  if (!policy || !form) return <p className="text-gray-500">Loading...</p>

  const submit = () => {
    try {
      const days: Record<string, number> = {}
      daysText.split(',').map((s) => s.trim()).filter(Boolean).forEach((pair) => {
        const [k, v] = pair.split(':').map((x) => x.trim())
        if (!k || v === undefined || isNaN(Number(v))) throw new Error(`Bad days entry "${pair}" (use year:days)`)
        days[k] = Number(v)
      })
      const tiers = tiersText.split(',').map((s) => s.trim()).filter(Boolean).map((pair) => {
        const [y, p] = pair.split(':').map((x) => Number(x.trim()))
        if (isNaN(y) || isNaN(p)) throw new Error(`Bad carryover entry "${pair}" (use years:payout%)`)
        return { min_years: y, payout_pct: p }
      })
      save.mutate({ ...form, days_by_service_year: days, carryover_tiers: tiers })
    } catch (e) {
      setError(errMsg(e))
    }
  }
  const set = <K extends keyof PayPolicyUpdate>(k: K, v: PayPolicyUpdate[K]) => setForm({ ...form, [k]: v })
  const ro = !isAdmin

  return (
    <div className="space-y-4">
      {!policy.configured && (
        <div className="bg-amber-50 border border-amber-200 text-amber-800 px-4 py-3 rounded-lg text-sm">
          No time-off rules saved for this company yet. Balances use the default rules shown below.
        </div>
      )}
      <p className="text-sm text-gray-600">
        The work week, pay cycle and payday are set under Administration,{' '}
        {isAdmin ? <Link to="/pay-calendar" className="text-primary-600 underline">Work Week</Link> : 'Work Week'}.
      </p>
      {isAdmin && (
        // keep the work week and pay cycle as saved; only fill in the time-off rules
        <button className="btn-secondary text-sm" onClick={() => load({
          ...NFM_STANDARD,
          week_start_day: form.week_start_day,
          cycle_anchor_end_a: form.cycle_anchor_end_a,
          cycle_anchor_end_b: form.cycle_anchor_end_b,
          payday_offset_days: form.payday_offset_days,
        })}>Fill in NFM standard values</button>
      )}

      <div className="card p-4 space-y-3">
        <h3 className="font-semibold text-gray-900">Time off</h3>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          <div>
            <label className="label">Hours per day</label>
            <input type="number" className="input" disabled={ro} value={form.hours_per_day}
              onChange={(e) => set('hours_per_day', Number(e.target.value))} />
          </div>
          <div>
            <label className="label">Sick days per year</label>
            <input type="number" className="input" disabled={ro} value={form.sick_days_per_year}
              onChange={(e) => set('sick_days_per_year', Number(e.target.value))} />
          </div>
          <div className="md:col-span-2">
            <label className="label">Personal + sick days per year, by completed service years (year:days)</label>
            <input className="input" disabled={ro} value={daysText} onChange={(e) => setDaysText(e.target.value)} />
            <p className="text-xs text-gray-500 mt-1">Past the last year listed, one day is added per year.</p>
          </div>
          <div>
            <label className="label">New-hire wait before earning (days)</label>
            <input type="number" className="input" disabled={ro} value={form.new_hire_wait_days}
              onChange={(e) => set('new_hire_wait_days', Number(e.target.value))} />
          </div>
          <div>
            <label className="label">Use carried-over personal time within (days)</label>
            <input type="number" className="input" disabled={ro} value={form.carryover_use_days}
              onChange={(e) => set('carryover_use_days', Number(e.target.value))} />
          </div>
          <div className="md:col-span-2">
            <label className="label">Carryover by completed years at Dec 31 (years:payout%)</label>
            <input className="input" disabled={ro} value={tiersText} onChange={(e) => setTiersText(e.target.value)} />
            <p className="text-xs text-gray-500 mt-1">Below the lowest number of years, unused personal time is forfeited on Dec 31.</p>
          </div>
          <div>
            <label className="label">Minimum approved hours per pay cycle to earn (blank = no minimum)</label>
            <input type="number" className="input" disabled={ro} value={form.min_cycle_hours ?? ''}
              onChange={(e) => set('min_cycle_hours', e.target.value === '' ? null : Number(e.target.value))} />
          </div>
          <div>
            <label className="label">Check the minimum from (MyHours data complete from)</label>
            <input type="date" className="input" disabled={ro} value={form.tracking_start_date ?? ''}
              onChange={(e) => set('tracking_start_date', e.target.value || null)} />
          </div>
        </div>
      </div>

      {error && <p className="text-sm text-red-600">{error}</p>}
      {msg && <p className="text-sm text-green-700">{msg}</p>}
      {isAdmin && (
        <button className="btn-primary" disabled={save.isPending} onClick={submit}>
          {save.isPending ? 'Saving...' : 'Save time-off rules'}
        </button>
      )}
    </div>
  )
}

export default function TimeOffAdmin() {
  const { user } = useAuth()
  const isAdmin = !!user?.is_admin
  const [tab, setTab] = useState<Tab>('balances')
  const tabs: [Tab, string][] = [['balances', 'Balances'], ['holidays', 'Holidays'], ['policy', 'Rules']]
  return (
    <div className="space-y-4">
      <h2 className="text-2xl font-bold text-gray-900">Time Off - Team</h2>
      <div className="flex gap-2">
        {tabs.map(([k, label]) => (
          <button key={k} onClick={() => setTab(k)}
            className={`px-3 py-1.5 rounded-lg text-sm font-medium ${tab === k ? 'bg-primary-600 text-white' : 'bg-gray-200 text-gray-800'}`}>
            {label}
          </button>
        ))}
      </div>
      {tab === 'balances' && <Balances isAdmin={isAdmin} />}
      {tab === 'holidays' && <Holidays isAdmin={isAdmin} />}
      {tab === 'policy' && <Policy isAdmin={isAdmin} />}
    </div>
  )
}
