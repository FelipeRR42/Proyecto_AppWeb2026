import { useEffect, useState } from 'react'
import {
  getSessionUser,
  subscribeToSessionChanges,
  type SessionUser,
} from '../services/auth'

export function useSessionUser(): SessionUser | null {
  const [user, setUser] = useState(getSessionUser)

  useEffect(() => subscribeToSessionChanges(() => setUser(getSessionUser())), [])

  return user
}
