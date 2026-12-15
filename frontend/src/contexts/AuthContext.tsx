import { createContext, useContext, useState, useEffect, useCallback } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import type { User } from '../types'
import * as api from '../services/api'

interface AuthContextType {
  user: User | null
  isAuthenticated: boolean
  isLoading: boolean
  /** Resolves to the sign-in result; when it carries an access token the user is signed in. */
  login: (email: string, password: string) => Promise<api.LoginResult>
  /** Finish signing in with an access token from a 2FA step. */
  completeLogin: (accessToken: string) => Promise<void>
  logout: () => void
}

const AuthContext = createContext<AuthContextType | undefined>(undefined)

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [isLoading, setIsLoading] = useState(true)
  // Cached server data belongs to whoever was signed in; drop it whenever the user changes,
  // so the next person never sees the previous person's timesheets, balances or settings.
  const queryClient = useQueryClient()

  const loadUser = useCallback(async () => {
    const token = localStorage.getItem('token')
    if (!token) {
      setIsLoading(false)
      return
    }

    try {
      const userData = await api.getCurrentUser()
      setUser(userData)
    } catch {
      localStorage.removeItem('token')
    } finally {
      setIsLoading(false)
    }
  }, [])

  useEffect(() => {
    loadUser()
  }, [loadUser])

  const completeLogin = async (accessToken: string) => {
    queryClient.clear()
    localStorage.setItem('token', accessToken)
    await loadUser()
  }

  const login = async (email: string, password: string) => {
    const result = await api.login(email, password)
    if (result.access_token) await completeLogin(result.access_token)
    return result
  }

  const logout = () => {
    localStorage.removeItem('token')
    queryClient.clear()
    setUser(null)
  }

  return (
    <AuthContext.Provider
      value={{
        user,
        isAuthenticated: !!user,
        isLoading,
        login,
        completeLogin,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  const context = useContext(AuthContext)
  if (context === undefined) {
    throw new Error('useAuth must be used within an AuthProvider')
  }
  return context
}
