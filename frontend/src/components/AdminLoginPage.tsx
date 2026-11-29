import { useState, type FormEvent } from 'react'
import { BusFront, Eye, EyeOff } from 'lucide-react'
import { clearSession, login, logoutSession, saveSession } from '../services/auth'

export default function AdminLoginPage() {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')

    setLoading(true)
    try {
      const session = await login(email.trim(), password)
      const isAdministrator =
        session.role === 'administrador' ||
        session.is_staff === true ||
        session.is_superuser === true

      if (!isAdministrator) {
        try {
          await logoutSession()
        } finally {
          clearSession()
        }
        setError('Acceso denegado: esta cuenta no tiene permisos de administrador.')
        return
      }

      saveSession(session)
      window.location.assign('/admin/')
    } catch (loginError) {
      setError(
        loginError instanceof Error
          ? loginError.message
          : 'Ocurrió un error inesperado. Inténtalo nuevamente.',
      )
    } finally {
      setLoading(false)
    }
  }

  return (
    <main className="admin-login-page">
      <section className="admin-login-card" aria-labelledby="admin-login-title">
        <a className="admin-login-brand" href="/" aria-label="MiTransporte, inicio">
          <span className="admin-login-brand-icon">
            <BusFront size={21} strokeWidth={2.2} aria-hidden="true" />
          </span>
          <span>MiTransporte</span>
          <span className="admin-login-badge">Administración</span>
        </a>

        <h1 id="admin-login-title">Acceso de Administradores</h1>
        <p className="admin-login-intro">
          Ingresa con tus credenciales autorizadas para gestionar viajes y pasajeros
        </p>

        <form className="admin-login-form" onSubmit={handleSubmit} noValidate>
          <label htmlFor="admin-email">Correo corporativo / administrador</label>
          <input
            autoComplete="username"
            id="admin-email"
            name="email"
            onChange={(event) => setEmail(event.target.value)}
            placeholder="admin@mitransporte.cl"
            type="email"
            value={email}
          />

          <label htmlFor="admin-password">Contraseña</label>
          <div className="admin-password-field">
            <input
              autoComplete="current-password"
              id="admin-password"
              name="password"
              onChange={(event) => setPassword(event.target.value)}
              placeholder="••••••••"
              type={showPassword ? 'text' : 'password'}
              value={password}
            />
            <button
              className="admin-password-toggle"
              type="button"
              aria-label={showPassword ? 'Ocultar contraseña' : 'Mostrar contraseña'}
              onClick={() => setShowPassword((visible) => !visible)}
            >
              {showPassword ? <EyeOff size={17} /> : <Eye size={17} />}
            </button>
          </div>

          {error && (
            <p className="admin-login-error" role="alert">
              {error}
            </p>
          )}

          <button className="admin-login-submit" disabled={loading} type="submit">
            {loading ? 'Verificando acceso…' : 'Ingresar al panel'}
          </button>
        </form>

        <a className="admin-login-back" href="/">
          ← Volver al sitio público de MiTransporte
        </a>
      </section>
    </main>
  )
}
