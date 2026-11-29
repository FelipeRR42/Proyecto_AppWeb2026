import { useEffect, useState } from 'react'
import { Bell, BusFront, LogOut, UserRound } from 'lucide-react'
import BackButton from './BackButton'
import { logoutSession } from '../services/auth'
import { useSessionUser } from '../hooks/useSessionUser'
import {
  getUnreadNotificationCount,
  subscribeToNotificationChanges,
} from '../services/notifications'

export default function SiteHeader() {
  const isSearchPage = window.location.pathname.replace(/\/+$/, '') === '/viajes'
  const user = useSessionUser()
  const [unreadCount, setUnreadCount] = useState<number | null>(null)
  const [notificationCountError, setNotificationCountError] = useState(false)

  useEffect(() => {
    if (user?.role !== 'pasajero') {
      setUnreadCount(null)
      setNotificationCountError(false)
      return
    }

    let active = true
    let loadingCount = false
    let refreshRequested = false
    const refreshCount = async () => {
      if (loadingCount) {
        refreshRequested = true
        return
      }
      loadingCount = true
      do {
        refreshRequested = false
        try {
          const count = await getUnreadNotificationCount()
          if (active) {
            setUnreadCount(count)
            setNotificationCountError(false)
          }
        } catch {
          if (active) {
            setUnreadCount(null)
            setNotificationCountError(true)
          }
        }
      } while (active && refreshRequested)
      loadingCount = false
    }
    const refreshWhenVisible = () => {
      if (document.visibilityState === 'visible') void refreshCount()
    }

    void refreshCount()
    const interval = window.setInterval(() => void refreshCount(), 60_000)
    const unsubscribe = subscribeToNotificationChanges(() => void refreshCount())
    window.addEventListener('focus', refreshWhenVisible)
    document.addEventListener('visibilitychange', refreshWhenVisible)
    return () => {
      active = false
      window.clearInterval(interval)
      unsubscribe()
      window.removeEventListener('focus', refreshWhenVisible)
      document.removeEventListener('visibilitychange', refreshWhenVisible)
    }
  }, [user])

  async function logout() {
    try {
      await logoutSession()
      window.location.assign('/')
    } catch (logoutError) {
      window.alert(
        logoutError instanceof Error
          ? logoutError.message
          : 'No se pudo cerrar la sesión.',
      )
    }
  }

  return (
    <header className="site-header">
      <a className="brand" href="/" aria-label="MiTransporte, inicio">
        <span className="brand-icon">
          <BusFront size={16} strokeWidth={2.2} aria-hidden="true" />
        </span>
        <span>MiTransporte</span>
      </a>

      <nav className="header-actions" aria-label="Cuenta">
        {isSearchPage && <BackButton />}
        {user ? (
          <>
            <div className="account-profile">
              <strong>{user.nombre_completo || 'Sesión iniciada'}</strong>
              <span>{user.role === 'administrador' ? 'Administrador' : 'Pasajero'}</span>
            </div>
            {user.role === 'pasajero' && (
              <>
                <a className="account-button account-nav-link" href="/perfil" aria-label="Mi perfil">
                  <UserRound size={14} aria-hidden="true" />
                  <span>Perfil</span>
                </a>
                <a
                  className="account-button account-nav-link"
                  href="/notificaciones"
                  aria-label={
                    notificationCountError
                      ? 'Mis notificaciones; no se pudo actualizar el contador'
                      : unreadCount
                        ? `Mis notificaciones; ${unreadCount} sin leer`
                        : 'Mis notificaciones'
                  }
                  title={
                    notificationCountError
                      ? 'No se pudo actualizar la cantidad de avisos sin leer'
                      : undefined
                  }
                >
                  <Bell size={14} aria-hidden="true" />
                  <span>Avisos</span>
                  {notificationCountError ? (
                    <span className="notification-count-error" aria-hidden="true">!</span>
                  ) : unreadCount !== null && unreadCount > 0 ? (
                    <span className="notification-count-badge" aria-hidden="true">
                      {unreadCount > 99 ? '99+' : unreadCount}
                    </span>
                  ) : null}
                </a>
              </>
            )}
            <button
              className="account-button account-logout"
              type="button"
              aria-label="Cerrar sesión"
              title="Cerrar sesión"
              onClick={logout}
            >
              <LogOut size={14} aria-hidden="true" />
            </button>
          </>
        ) : (
          <>
            <a className="account-button" href="/ingresar">
              Ingresar
            </a>
            <a className="account-button account-button-primary" href="/registro">
              Registrarse
            </a>
          </>
        )}
      </nav>
    </header>
  )
}
