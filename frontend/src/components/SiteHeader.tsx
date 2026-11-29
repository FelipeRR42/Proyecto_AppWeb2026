import { Bell, BusFront, LogOut, UserRound } from 'lucide-react'
import BackButton from './BackButton'
import { logoutSession } from '../services/auth'
import { useSessionUser } from '../hooks/useSessionUser'

export default function SiteHeader() {
  const isSearchPage = window.location.pathname.replace(/\/+$/, '') === '/viajes'
  const user = useSessionUser()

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
                  aria-label="Mis notificaciones"
                >
                  <Bell size={14} aria-hidden="true" />
                  <span>Avisos</span>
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
            <a className="account-button" href="/login">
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
