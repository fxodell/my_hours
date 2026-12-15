import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { addDays, format, parseISO } from 'date-fns'
import { useCompany } from '../contexts/CompanyContext'
import * as api from '../services/api'
import type { PayPolicyUpdate } from '../types/pto'

// Python weekday numbering, as stored in pay_policies.week_start_day: 0 = Monday ... 6 = Sunday
const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']

type CalendarFields = Pick<PayPolicyUpdate, 'week_start_day' | 'cycle_anchor_end_a' | 'cycle_anchor_end_b' | 'payday_offset_days'>

const weekEndDay = (startDay: number) => (startDay + 6) % 7
const pyWeekday = (iso: string) => (parseISO(iso).getDay() + 6) % 7 // JS getDay: 0 = Sunday

/** Move a date forward (0-6 days) to the last day of a week that starts on startDay. */
function snapToWeekEnd(iso: string, startDay: number): string {
  const shift = (weekEndDay(startDay) - pyWeekday(iso) + 7) % 7
  return format(addDays(parseISO(iso), shift), 'yyyy-MM-dd')
}

function errMsg(e: unknown) {
  return e instanceof Error ? e.message : 'Something went wrong'
}

export default function PayCalendar() {
  const qc = useQueryClient()
  const { companyParam } = useCompany()
  const { data: policy } = useQuery({
    queryKey: ['payPolicy', companyParam],
    queryFn: () => api.getPayPolicy(companyParam),
  })
  const [form, setForm] = useState<CalendarFields | null>(null)
  const [msg, setMsg] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    if (policy && !form) {
      const { week_start_day, cycle_anchor_end_a, cycle_anchor_end_b, payday_offset_days } = policy
      setForm({ week_start_day, cycle_anchor_end_a, cycle_anchor_end_b, payday_offset_days })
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

  const set = <K extends keyof CalendarFields>(k: K, v: CalendarFields[K]) => {
    setForm({ ...form, [k]: v })
    setMsg('')
  }

  // Changing the start day moves the cycle end dates to the new last day of the week,
  // so the policy always passes the backend's "cycle ends on the last day of a week" check.
  const changeStartDay = (startDay: number) => {
    setForm({
      ...form,
      week_start_day: startDay,
      cycle_anchor_end_a: snapToWeekEnd(form.cycle_anchor_end_a, startDay),
      cycle_anchor_end_b: form.cycle_anchor_end_b ? snapToWeekEnd(form.cycle_anchor_end_b, startDay) : null,
    })
    setMsg('')
  }

  const submit = () => {
    // Keep the time-off rules as they are; only the calendar fields change here.
    const { configured: _c, company_id: _id, ...current } = policy
    save.mutate({ ...current, ...form })
  }

  const endName = WEEKDAYS[weekEndDay(form.week_start_day)]

  return (
    <div className="space-y-4">
      <h2 className="text-2xl font-bold text-gray-900">Work Week & Pay Calendar</h2>

      {!policy.configured && (
        <div className="bg-amber-50 border border-amber-200 text-amber-800 px-4 py-3 rounded-lg text-sm">
          Nothing saved for this company yet, so the defaults shown below apply (Sunday to Saturday weeks).
        </div>
      )}

      <div className="card p-4 space-y-3">
        <h3 className="font-semibold text-gray-900">Work week</h3>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          <div>
            <label className="label">Week starts on</label>
            <select className="input" value={form.week_start_day}
              onChange={(e) => changeStartDay(Number(e.target.value))}>
              {WEEKDAYS.map((w, i) => <option key={w} value={i}>{w}</option>)}
            </select>
          </div>
          <div>
            <label className="label">Week ends on</label>
            <input className="input bg-gray-50" value={endName} disabled readOnly />
          </div>
        </div>
        <p className="text-xs text-gray-500">
          Weeks are always 7 days, so the end day follows the start day. Changing the start day only affects new pay
          periods; existing ones keep their dates, and at the switch a short period fills the gap so no day is counted twice.
        </p>
      </div>

      <div className="card p-4 space-y-3">
        <h3 className="font-semibold text-gray-900">Pay cycle</h3>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          <div>
            <label className="label">Any pay-cycle end date, group A (a {endName})</label>
            <input type="date" className="input" value={form.cycle_anchor_end_a}
              onChange={(e) => set('cycle_anchor_end_a', e.target.value)} />
          </div>
          <div>
            <label className="label">Any pay-cycle end date, group B (blank = A + 1 week)</label>
            <input type="date" className="input" value={form.cycle_anchor_end_b ?? ''}
              onChange={(e) => set('cycle_anchor_end_b', e.target.value || null)} />
          </div>
          <div>
            <label className="label">Payday (days after the cycle ends)</label>
            <input type="number" className="input" value={form.payday_offset_days}
              onChange={(e) => set('payday_offset_days', Number(e.target.value))} />
          </div>
        </div>
        <p className="text-xs text-gray-500">
          Pay cycles are two weeks. Time off is earned on each payday.
        </p>
      </div>

      {error && <p className="text-sm text-red-600">{error}</p>}
      {msg && <p className="text-sm text-green-700">{msg}</p>}
      <button className="btn-primary" disabled={save.isPending} onClick={submit}>
        {save.isPending ? 'Saving...' : 'Save'}
      </button>
    </div>
  )
}
