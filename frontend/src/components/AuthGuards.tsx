import type { ReactNode } from 'react'
import { useSessionUser } from '../hooks/useSessionUser'

export function AdminRoute({ children }: { children: ReactNode }) {
  const sessionUser = useSessionUser()

  if (!sessionUser || sessionUser.role !== 'administrador') {
    window.location.replace('/admin/login')
    return null
  }

  return <>{children}</>
}

export function PrivateRoute({ children }: { children: ReactNode }) {
  const sessionUser = useSessionUser()

  if (!sessionUser || sessionUser.role !== 'pasajero') {
    window.location.replace('/ingresar')
    return null
  }

  return <>{children}</>
}
