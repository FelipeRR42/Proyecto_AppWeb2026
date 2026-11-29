import { useState, type FormEvent } from 'react'
import { BusFront, Eye, EyeOff } from 'lucide-react'
import { clearSession, login, logoutSession, saveSession } from '../services/auth'

export default function LoginPage() {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [showPassword, setShowPassword] = useState(false)

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')

    const normalizedEmail = email.trim()
    setLoading(true)
    try {
      const session = await login(normalizedEmail, password)
      if (session.role !== 'pasajero') {
        try {
          await logoutSession()
        } finally {
          clearSession()
        }
        setError('Este acceso es exclusivo para pasajeros. Usa el portal de administración.')
        return
      }
      saveSession(session)
      window.location.assign('/')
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
    <main className="login-page">
      <div className="login-content">
        <a className="login-brand" href="/" aria-label="MiTransporte, inicio">
          <span className="login-brand-icon">
            <BusFront size={21} strokeWidth={2.2} aria-hidden="true" />
          </span>
          <span>MiTransporte</span>
        </a>

        <section className="login-card" aria-labelledby="login-title">
          <h1 id="login-title">Bienvenido de vuelta</h1>
          <p className="login-intro">
            Ingresa para reservar y gestionar tus viajes a conciertos
          </p>
          {new URLSearchParams(window.location.search).get('registered') === '1' && (
            <p className="login-success" role="status">
              Tu cuenta fue creada. Ya puedes iniciar sesión.
            </p>
          )}

          <form className="login-form" onSubmit={handleSubmit} noValidate>
            <label htmlFor="login-email">Correo electrónico</label>
            <input
              autoComplete="email"
              id="login-email"
              name="email"
              onChange={(event) => setEmail(event.target.value)}
              placeholder="tu@correo.com"
              type="email"
              value={email}
            />

            <label htmlFor="login-password">Contraseña</label>
            <div className="password-field">
              <input
                autoComplete="current-password"
                id="login-password"
                name="password"
                onChange={(event) => setPassword(event.target.value)}
                placeholder="••••••••"
                type={showPassword ? 'text' : 'password'}
                value={password}
              />
              <button
                className="password-toggle"
                type="button"
                aria-label={showPassword ? 'Ocultar contraseña' : 'Mostrar contraseña'}
                onClick={() => setShowPassword((visible) => !visible)}
              >
                {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
              </button>
            </div>

            {error && (
              <p className="login-error" role="alert">
                {error}
              </p>
            )}

            <button className="login-submit" disabled={loading} type="submit">
              {loading ? 'Iniciando sesión…' : 'Iniciar sesión'}
            </button>
          </form>

          <p className="login-register">
            ¿Aún no tienes cuenta? <a href="/registro">Regístrate aquí</a>
          </p>
          <a className="login-back-link" href="/">← Volver al inicio</a>
        </section>
      </div>
    </main>
  )
}
