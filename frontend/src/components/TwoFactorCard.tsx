import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import * as api from '../services/api'
import TwoFactorSetup, { BackupCodes } from './TwoFactorSetup'

type Mode = 'idle' | 'setup' | 'regenerate' | 'disable' | 'codes'

function errMsg(e: unknown) {
  return e instanceof Error ? e.message : 'Something went wrong'
}

/** Profile card: turn two-factor sign-in on/off and replace backup codes. */
export default function TwoFactorCard() {
  const qc = useQueryClient()
  const { data: status } = useQuery({ queryKey: ['twoFactorStatus'], queryFn: api.getTwoFactorStatus })
  const [mode, setMode] = useState<Mode>('idle')
  const [code, setCode] = useState('')
  const [password, setPassword] = useState('')
  const [codes, setCodes] = useState<string[]>([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const refresh = () => qc.invalidateQueries({ queryKey: ['twoFactorStatus'] })
  const reset = () => { setMode('idle'); setCode(''); setPassword(''); setError('') }

  const run = async (fn: () => Promise<void>) => {
    setBusy(true)
    setError('')
    try {
      await fn()
    } catch (e) {
      setError(errMsg(e))
    } finally {
      setBusy(false)
    }
  }

  if (!status) return null

  return (
    <div className="card p-4 space-y-3">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="font-semibold text-gray-900">Two-factor sign-in</h3>
          <p className="text-sm text-gray-500">
            {status.enabled
              ? `On. ${status.backup_codes_left} backup code${status.backup_codes_left === 1 ? '' : 's'} left.`
              : 'Off. Add a code from an authenticator app to your sign-in.'}
            {status.required && ' Required for admin accounts.'}
          </p>
        </div>
        {mode === 'idle' && !status.enabled && (
          <button className="btn-secondary" onClick={() => setMode('setup')}>Turn on</button>
        )}
      </div>

      {error && <div className="bg-red-50 border border-red-200 text-red-700 px-4 py-3 rounded-lg text-sm">{error}</div>}

      {mode === 'idle' && status.enabled && (
        <div className="flex flex-wrap gap-2">
          <button className="btn-secondary text-sm" onClick={() => setMode('regenerate')}>New backup codes</button>
          {!status.required && (
            <button className="btn-secondary text-sm" onClick={() => setMode('disable')}>Turn off</button>
          )}
        </div>
      )}

      {mode === 'setup' && (
        <TwoFactorSetup onCancel={reset} onComplete={() => { reset(); refresh() }} />
      )}

      {mode === 'codes' && <BackupCodes codes={codes} onDone={() => { reset(); refresh() }} />}

      {mode === 'regenerate' && (
        <form className="space-y-3" onSubmit={(e) => {
          e.preventDefault()
          run(async () => {
            const r = await api.regenerateBackupCodes(code)
            setCodes(r.backup_codes)
            setCode('')
            setMode('codes')
          })
        }}>
          <p className="text-sm text-gray-700">Your old backup codes stop working. Enter a code from your authenticator app.</p>
          <input className="input tracking-widest" inputMode="numeric" autoComplete="one-time-code" required
            value={code} onChange={(e) => setCode(e.target.value)} placeholder="123456" maxLength={7} />
          <div className="flex gap-2">
            <button type="button" className="btn-secondary flex-1" onClick={reset}>Cancel</button>
            <button type="submit" className="btn-primary flex-1" disabled={busy}>Get new codes</button>
          </div>
        </form>
      )}

      {mode === 'disable' && (
        <form className="space-y-3" onSubmit={(e) => {
          e.preventDefault()
          run(async () => {
            await api.disableTwoFactor(password, code)
            reset()
            refresh()
          })
        }}>
          <input type="password" className="input" required autoComplete="current-password" placeholder="Password"
            value={password} onChange={(e) => setPassword(e.target.value)} />
          <input className="input tracking-widest" required autoComplete="one-time-code" placeholder="Code or backup code"
            value={code} onChange={(e) => setCode(e.target.value)} maxLength={9} />
          <div className="flex gap-2">
            <button type="button" className="btn-secondary flex-1" onClick={reset}>Cancel</button>
            <button type="submit" className="btn-primary flex-1" disabled={busy}>Turn off</button>
          </div>
        </form>
      )}
    </div>
  )
}
