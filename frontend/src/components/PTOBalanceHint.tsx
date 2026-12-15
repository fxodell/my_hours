import { Link } from 'react-router-dom'
import type { PTOBalance } from '../types/pto'

/** Shows the balance for the PTO type being entered, and warns before it goes negative. */
export default function PTOBalanceHint({
  type, date, hours, balance,
}: { type: string; date: string; hours: number; balance?: PTOBalance }) {
  if (!balance) return null
  const box = 'rounded-lg px-3 py-2 text-sm border'
  if (type === 'personal' || type === 'sick') {
    const b = balance[type]
    const after = b.available_after_pending - hours
    const label = type === 'personal' ? 'personal' : 'sick'
    return (
      <div className={`${box} ${after < 0 ? 'bg-amber-50 border-amber-200 text-amber-800' : 'bg-gray-50 border-gray-200 text-gray-700'}`}>
        <p>
          {b.available.toFixed(2)} h {label} available
          {b.pending > 0 ? `, ${b.pending.toFixed(2)} h already pending` : ''}. After this entry:{' '}
          <b>{after.toFixed(2)} h</b>.
        </p>
        {after < 0 && (
          <p className="mt-1">
            {type === 'sick'
              ? 'This goes below zero. A supervisor can approve sick time beyond the balance; otherwise it may be unpaid.'
              : 'This goes below zero. Time taken beyond the earned balance may not be paid as PTO.'}
          </p>
        )}
        <Link to="/time-off" className="text-primary-600 text-xs">See balances</Link>
      </div>
    )
  }
  if (type === 'holiday') {
    const h = balance.holiday.list.find((x) => x.date === date)
    if (balance.holiday.total_days === 0) return null
    return h ? (
      <div className={`${box} bg-green-50 border-green-200 text-green-800`}>{h.name} is a company holiday.</div>
    ) : (
      <div className={`${box} bg-amber-50 border-amber-200 text-amber-800`}>
        {date} is not on the company holiday list. Check the date (or the client&apos;s holiday schedule).
      </div>
    )
  }
  return null
}
