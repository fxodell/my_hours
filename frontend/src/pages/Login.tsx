import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useAuth } from '../contexts/AuthContext'
import TwoFactorSetup from '../components/TwoFactorSetup'
import * as api from '../services/api'

type Step = 'password' | 'code' | 'setup'

export default function Login() {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [isLoading, setIsLoading] = useState(false)
  const [step, setStep] = useState<Step>('password')
  const [mfaToken, setMfaToken] = useState('')
  const [code, setCode] = useState('')

  const { login, completeLogin } = useAuth()
  const navigate = useNavigate()

  const startOver = () => {
    setStep('password')
    setMfaToken('')
    setCode('')
    setPassword('')
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError('')
    setIsLoading(true)

    try {
      const result = await login(email, password)
      if (result.access_token) {
        navigate('/')
      } else if (result.mfa_token) {
        setMfaToken(result.mfa_token)
        setStep(result.mfa_setup_required ? 'setup' : 'code')
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Login failed')
    } finally {
      setIsLoading(false)
    }
  }

  const handleCode = async (e: React.FormEvent) => {
    e.preventDefault()
    setError('')
    setIsLoading(true)
    try {
      const result = await api.verifyTwoFactor(mfaToken, code)
      if (result.access_token) {
        await completeLogin(result.access_token)
        navigate('/')
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Incorrect code')
      setCode('')
    } finally {
      setIsLoading(false)
    }
  }

  if (step !== 'password') {
    return (
      <div className="min-h-screen flex flex-col justify-center px-6 py-12 bg-gray-50">
        <div className="sm:mx-auto sm:w-full sm:max-w-md">
          <h1 className="text-center text-3xl font-bold text-gray-900">MyHours</h1>
          <p className="mt-2 text-center text-sm text-gray-600">
            {step === 'code' ? 'Two-factor sign-in' : 'Set up two-factor sign-in'}
          </p>
        </div>
        <div className="mt-8 sm:mx-auto sm:w-full sm:max-w-md">
          <div className="card px-6 py-8 space-y-4">
            {step === 'setup' ? (
              <>
                <p className="text-sm text-gray-700">
                  Admin accounts need a second step at sign-in: a code from an authenticator app on your phone.
                  Set it up now to continue.
                </p>
                <TwoFactorSetup
                  setupToken={mfaToken}
                  onComplete={async (r) => {
                    if (r.access_token) {
                      await completeLogin(r.access_token)
                      navigate('/')
                    } else {
                      startOver()
                    }
                  }}
                />
              </>
            ) : (
              <form onSubmit={handleCode} className="space-y-6">
                {error && (
                  <div className="bg-red-50 border border-red-200 text-red-700 px-4 py-3 rounded-lg text-sm">{error}</div>
                )}
                <div>
                  <label htmlFor="code" className="label">Code from your authenticator app</label>
                  <input id="code" className="input tracking-widest" autoComplete="one-time-code" autoFocus required
                    value={code} onChange={(e) => setCode(e.target.value)} placeholder="123456" maxLength={9} />
                  <p className="text-xs text-gray-500 mt-1">Lost your phone? Enter one of your backup codes instead.</p>
                </div>
                <button type="submit" disabled={isLoading} className="btn-primary w-full">
                  {isLoading ? 'Checking...' : 'Verify'}
                </button>
              </form>
            )}
            <button type="button" className="text-sm text-primary-600 hover:text-primary-700" onClick={startOver}>
              Start over
            </button>
          </div>
        </div>
      </div>
    )
  }

  return (
    <div className="min-h-screen flex flex-col justify-center px-6 py-12 bg-gray-50">
      <div className="sm:mx-auto sm:w-full sm:max-w-md">
        <h1 className="text-center text-3xl font-bold text-gray-900">MyHours</h1>
        <p className="mt-2 text-center text-sm text-gray-600">
          Employee Timesheet Management
        </p>
      </div>

      <div className="mt-8 sm:mx-auto sm:w-full sm:max-w-md">
        <div className="card px-6 py-8">
          <form onSubmit={handleSubmit} className="space-y-6">
            {error && (
              <div className="bg-red-50 border border-red-200 text-red-700 px-4 py-3 rounded-lg text-sm">
                {error}
              </div>
            )}

            <div>
              <label htmlFor="email" className="label">
                Email address
              </label>
              <input
                id="email"
                type="email"
                required
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="input"
                placeholder="you@company.com"
              />
            </div>

            <div>
              <label htmlFor="password" className="label">
                Password
              </label>
              <input
                id="password"
                type="password"
                required
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="input"
                placeholder="••••••••"
              />
            </div>

            <div className="text-right">
              <Link
                to="/forgot-password"
                className="text-sm text-primary-600 hover:text-primary-700"
              >
                Forgot password?
              </Link>
            </div>

            <button
              type="submit"
              disabled={isLoading}
              className="btn-primary w-full"
            >
              {isLoading ? (
                <span className="flex items-center gap-2">
                  <svg className="animate-spin h-4 w-4" viewBox="0 0 24 24">
                    <circle
                      className="opacity-25"
                      cx="12"
                      cy="12"
                      r="10"
                      stroke="currentColor"
                      strokeWidth="4"
                      fill="none"
                    />
                    <path
                      className="opacity-75"
                      fill="currentColor"
                      d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"
                    />
                  </svg>
                  Signing in...
                </span>
              ) : (
                'Sign in'
              )}
            </button>
          </form>
        </div>
      </div>
    </div>
  )
}
