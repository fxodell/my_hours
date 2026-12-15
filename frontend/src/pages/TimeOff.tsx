import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { format, parseISO } from 'date-fns'
import { useAuth } from '../contexts/AuthContext'
import * as api from '../services/api'
import type { PTOBucketBalance, PTOCycle, PTOHistoryItem } from '../types/pto'

export const hrs = (n: number) => `${(Math.round(n * 100) / 100).toFixed(2)} h`
const days = (n: number, hpd: number) => `${(n / hpd).toFixed(1)} days`
const d = (iso: string, fmt = 'MMM d') => format(parseISO(iso), fmt)

const TYPE_LABEL: Record<string, string> = { personal: 'Personal', sick: 'Sick', holiday: 'Holiday', other: 'Other' }
const TYPE_DOT: Record<string, string> = {
  personal: 'bg-primary-500', sick: 'bg-amber-500', holiday: 'bg-green-500', other: 'bg-gray-400',
}
const STATUS_CHIP: Record<string, string> = {
  approved: 'bg-green-100 text-green-800',
  submitted: 'bg-yellow-100 text-yellow-800',
  draft: 'bg-gray-100 text-gray-800',
  rejected: 'bg-red-100 text-red-800',
}
const CYCLE_LABEL: Record<PTOCycle['status'], string> = {
  credited: 'Credited',
  future: 'Upcoming',
  not_eligible: 'Not eligible',
  waiting_period: 'New-hire wait',
  below_minimum: 'Under minimum hours',
  waiting_approval: 'Waiting for approval',
}

function BucketCard({ title, b, hpd, accent }: { title: string; b: PTOBucketBalance; hpd: number; accent: string }) {
  const negative = b.available < 0
  return (
    <div className="card p-4">
      <div className="flex items-center justify-between">
        <h3 className="font-semibold text-gray-900">{title}</h3>
        <span className={`h-2.5 w-2.5 rounded-full ${accent}`} />
      </div>
      <p className={`text-3xl font-bold mt-2 ${negative ? 'text-red-600' : 'text-gray-900'}`}>{hrs(b.available)}</p>
      <p className="text-sm text-gray-500">{days(b.available, hpd)} available now</p>
      {b.pending > 0 && (
        <p className="text-sm text-yellow-700 mt-1">
          {hrs(b.pending)} pending approval, {hrs(b.available_after_pending)} after
        </p>
      )}
      <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-sm mt-3 pt-3 border-t border-gray-100">
        <dt className="text-gray-500">Earned this year</dt>
        <dd className="text-right">{hrs(b.earned_ytd)}</dd>
        <dt className="text-gray-500">Used this year</dt>
        <dd className="text-right">{hrs(b.used_ytd)}</dd>
        <dt className="text-gray-500">Still to earn</dt>
        <dd className="text-right">{hrs(b.future_this_year)}</dd>
        <dt className="text-gray-500 font-medium">At year end</dt>
        <dd className="text-right font-medium">{hrs(b.year_end)}</dd>
      </dl>
      {b.base.kind === 'set' && (
        <p className="text-xs text-gray-500 mt-2">
          Counting from {hrs(b.base.hours)} set on {d(b.base.date, 'MMM d, yyyy')}
          {b.base.reason ? ` (${b.base.reason})` : ''}
        </p>
      )}
      {b.carryover && b.carryover.hours > 0 && (
        <p className="text-xs text-gray-600 mt-2">
          Includes {hrs(b.carryover.hours)} carried over. Remaining {hrs(b.carryover.remaining)}, use by{' '}
          {d(b.carryover.use_by, 'MMM d')}
          {b.carryover.expired > 0 ? `; ${hrs(b.carryover.expired)} expired` : ''}.
        </p>
      )}
    </div>
  )
}

function HistoryRow({ h }: { h: PTOHistoryItem }) {
  return (
    <li className="flex items-center justify-between py-2">
      <div className="flex items-center gap-2 min-w-0">
        <span className={`h-2 w-2 rounded-full shrink-0 ${TYPE_DOT[h.type]}`} />
        <div className="min-w-0">
          <p className="text-sm text-gray-900">
            {format(parseISO(h.date), 'EEE, MMM d')} <span className="text-gray-500">{TYPE_LABEL[h.type]}</span>
          </p>
          {h.notes && <p className="text-xs text-gray-500 truncate">{h.notes}</p>}
        </div>
      </div>
      <div className="flex items-center gap-2 shrink-0">
        <span className="text-sm tabular-nums">{hrs(h.hours)}</span>
        {h.timesheet_id ? (
          <Link to={`/timesheets/${h.timesheet_id}`}
            className={`px-2 py-0.5 rounded-full text-xs font-medium ${STATUS_CHIP[h.status]}`}>
            {h.status}
          </Link>
        ) : (
          <span className={`px-2 py-0.5 rounded-full text-xs font-medium ${STATUS_CHIP[h.status]}`}>{h.status}</span>
        )}
      </div>
    </li>
  )
}

export default function TimeOff() {
  const { user } = useAuth()
  const [params] = useSearchParams()
  const employeeId = params.get('employee') || undefined
  const viewingOther = !!employeeId && employeeId !== user?.id
  const [showCycles, setShowCycles] = useState(false)

  const { data: b, isLoading, error } = useQuery({
    queryKey: ['ptoBalance', employeeId ?? 'me'],
    queryFn: () => api.getPTOBalance({ employee_id: employeeId }),
  })
  const { data: adjustments } = useQuery({
    queryKey: ['ptoAdjustments', employeeId ?? 'me'],
    queryFn: () => api.getPTOAdjustments(employeeId),
  })

  if (isLoading) {
    return (
      <div className="flex justify-center py-12">
        <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-primary-600" />
      </div>
    )
  }
  if (error || !b) {
    return (
      <div className="bg-red-50 border border-red-200 text-red-700 px-4 py-3 rounded-lg text-sm">
        {error instanceof Error ? error.message : 'Could not load time off'}
      </div>
    )
  }

  const hpd = b.hours_per_day
  const pending = b.history.filter((h) => !h.counted)
  const counted = b.history.filter((h) => h.counted)
  const holidaysLeft = b.holiday.list.filter((h) => !h.past)

  return (
    <div className="space-y-4">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="text-2xl font-bold text-gray-900">Time Off</h2>
          <p className="text-gray-600 text-sm">
            {viewingOther ? `${b.employee.name} · ` : ''}as of {d(b.as_of, 'MMM d, yyyy')} · {b.service_years} years of service
          </p>
        </div>
        {!viewingOther && (
          <Link to="/pto" className="btn-primary text-sm shrink-0">Add PTO</Link>
        )}
      </div>

      {b.warnings.length > 0 && (
        <div className="bg-amber-50 border border-amber-200 text-amber-800 px-4 py-3 rounded-lg text-sm space-y-1">
          {b.warnings.map((w) => <p key={w}>{w}</p>)}
        </div>
      )}

      <div className="grid gap-4 md:grid-cols-3">
        <BucketCard title="Personal / Vacation" b={b.personal} hpd={hpd} accent="bg-primary-500" />
        <BucketCard title="Sick" b={b.sick} hpd={hpd} accent="bg-amber-500" />
        <div className="card p-4">
          <div className="flex items-center justify-between">
            <h3 className="font-semibold text-gray-900">Holidays</h3>
            <span className="h-2.5 w-2.5 rounded-full bg-green-500" />
          </div>
          <p className="text-3xl font-bold mt-2 text-gray-900">
            {b.holiday.left_days} <span className="text-lg font-medium text-gray-500">of {b.holiday.total_days}</span>
          </p>
          <p className="text-sm text-gray-500">company holidays left in {b.year}</p>
          {b.holiday.total_days === 0 ? (
            <p className="text-sm text-gray-500 mt-3">No company holidays set up for {b.year} yet.</p>
          ) : (
            <ul className="mt-3 pt-3 border-t border-gray-100 text-sm space-y-1">
              {(holidaysLeft.length ? holidaysLeft : b.holiday.list.slice(-2)).map((h) => (
                <li key={h.date} className={`flex justify-between ${h.past ? 'text-gray-400' : ''}`}>
                  <span>{h.name}</span>
                  <span className="tabular-nums">{format(parseISO(h.date), 'EEE, MMM d')}</span>
                </li>
              ))}
            </ul>
          )}
          <p className="text-xs text-gray-500 mt-2">{hrs(b.holiday.used_hours)} of holiday time on approved timesheets</p>
        </div>
      </div>

      <div className="card p-4 text-sm text-gray-700 space-y-1">
        <p>
          {b.pto_eligible ? (
            <>
              Each payday adds <b>{hrs(b.rate.personal_per_cycle)}</b> personal and <b>{hrs(b.rate.sick_per_cycle)}</b> sick
              ({b.rate.days_per_year} days a year, {b.rate.sick_days_per_year} of them sick).
              {b.next_payday && <> Next payday: <b>{d(b.next_payday, 'EEE, MMM d')}</b>.</>}
            </>
          ) : (
            'This employee does not earn personal or sick time.'
          )}
        </p>
        <p>
          Current pay cycle: {d(b.current_cycle.start)} to {d(b.current_cycle.end, 'MMM d, yyyy')}, paid {d(b.current_cycle.payday)}.
        </p>
        <p>
          Unused personal time at the end of {b.year}:{' '}
          {b.carryover_rule.carries_over && b.carryover_rule.use_by
            ? `carries over; use it by ${d(b.carryover_rule.use_by, 'MMM d, yyyy')} or ask for a ${b.carryover_rule.payout_pct}% payout.`
            : 'is forfeited on Dec 31.'}{' '}
          Sick time does not carry over.
        </p>
        <p className="text-gray-500">Only time off on approved timesheets is taken off your balance.</p>
      </div>

      {pending.length > 0 && (
        <div className="card p-4">
          <h3 className="font-semibold text-gray-900">Pending approval</h3>
          <p className="text-xs text-gray-500 mb-1">Not taken off the balance until the timesheet is approved.</p>
          <ul className="divide-y divide-gray-100">{pending.map((h) => <HistoryRow key={h.id ?? h.date + h.type} h={h} />)}</ul>
        </div>
      )}

      <div className="card p-4">
        <h3 className="font-semibold text-gray-900 mb-1">Time off taken in {b.year}</h3>
        {counted.length === 0 ? (
          <p className="text-sm text-gray-500">None yet.</p>
        ) : (
          <ul className="divide-y divide-gray-100">{counted.map((h) => <HistoryRow key={h.id ?? h.date + h.type} h={h} />)}</ul>
        )}
      </div>

      {adjustments && adjustments.length > 0 && (
        <div className="card p-4">
          <h3 className="font-semibold text-gray-900 mb-1">Balance changes by payroll</h3>
          <ul className="divide-y divide-gray-100">
            {adjustments.map((a) => (
              <li key={a.id} className="py-2 text-sm flex justify-between gap-3">
                <div>
                  <p className="text-gray-900">
                    {a.kind === 'set' ? `${TYPE_LABEL[a.bucket]} set to ${hrs(Number(a.hours))}` :
                      `${TYPE_LABEL[a.bucket]} ${Number(a.hours) >= 0 ? '+' : ''}${hrs(Number(a.hours))}`}
                  </p>
                  <p className="text-xs text-gray-500">{a.reason}{a.created_by_name ? ` · by ${a.created_by_name}` : ''}</p>
                </div>
                <span className="text-gray-500 shrink-0">{d(a.effective_date, 'MMM d, yyyy')}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="card p-4">
        <button onClick={() => setShowCycles(!showCycles)} className="w-full flex justify-between items-center">
          <h3 className="font-semibold text-gray-900">Paydays in {b.year}</h3>
          <span className="text-sm text-primary-600">{showCycles ? 'Hide' : 'Show'}</span>
        </button>
        {showCycles && (
          <div className="overflow-x-auto mt-2">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-gray-500">
                  <th className="py-1 pr-2 font-medium">Payday</th>
                  <th className="py-1 pr-2 font-medium">Pay cycle</th>
                  <th className="py-1 pr-2 font-medium text-right">Personal</th>
                  <th className="py-1 pr-2 font-medium text-right">Sick</th>
                  <th className="py-1 font-medium">Status</th>
                </tr>
              </thead>
              <tbody>
                {b.cycles.map((c) => (
                  <tr key={c.payday} className={`border-t border-gray-100 ${c.status === 'future' ? 'text-gray-400' : ''}`}>
                    <td className="py-1 pr-2 whitespace-nowrap">{d(c.payday)}</td>
                    <td className="py-1 pr-2 whitespace-nowrap">{d(c.start)} - {d(c.end)}</td>
                    <td className="py-1 pr-2 text-right tabular-nums">{c.personal.toFixed(2)}</td>
                    <td className="py-1 pr-2 text-right tabular-nums">{c.sick.toFixed(2)}</td>
                    <td className="py-1 whitespace-nowrap">{CYCLE_LABEL[c.status]}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
