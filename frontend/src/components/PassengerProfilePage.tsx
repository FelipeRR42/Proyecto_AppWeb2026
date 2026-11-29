import { useEffect, useState, type FormEvent } from 'react'
import { Save, UserRound } from 'lucide-react'
import SiteHeader from './SiteHeader'
import {
  getCurrentPassengerProfile,
  saveSession,
  updateCurrentPassengerProfile,
  type PassengerProfile,
} from '../services/auth'
import { useSessionUser } from '../hooks/useSessionUser'

export default function PassengerProfilePage() {
  const sessionUser = useSessionUser()
  const [profile, setProfile] = useState<PassengerProfile | null>(null)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')

  useEffect(() => {
    if (!sessionUser) {
      window.location.replace('/login')
      return
    }
    if (sessionUser.role !== 'pasajero') {
      window.location.replace('/admin/')
      return
    }
    getCurrentPassengerProfile()
      .then(setProfile)
      .catch((reason: unknown) => {
        setError(reason instanceof Error ? reason.message : 'No se pudo cargar el perfil.')
      })
      .finally(() => setLoading(false))
  }, [sessionUser])

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!profile) return
    setError('')
    setSuccess('')
    if (newPassword && !currentPassword) {
      setError('Ingresa tu contraseña actual para cambiarla.')
      return
    }
    setSaving(true)
    try {
      const updated = await updateCurrentPassengerProfile({
        nombre_completo: profile.nombre_completo,
        correo_electronico: profile.correo_electronico,
        telefono: profile.telefono,
        direccion_retorno_predeterminada: profile.direccion_retorno_predeterminada,
        ...(newPassword
          ? {
              contrasenia_actual: currentPassword,
              contrasenia_nueva: newPassword,
            }
          : {}),
      })
      setProfile(updated)
      saveSession({ role: 'pasajero', nombre_completo: updated.nombre_completo })
      setCurrentPassword('')
      setNewPassword('')
      setSuccess('Tu perfil se actualizó correctamente.')
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'No se pudo actualizar el perfil.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <>
      <SiteHeader />
      <main className="account-page">
        <div className="account-page-heading">
          <span className="account-page-icon"><UserRound size={20} aria-hidden="true" /></span>
          <div>
            <p className="section-kicker">Tu cuenta</p>
            <h1 className="page-title">Perfil de pasajero</h1>
            <p className="account-page-intro">Mantén tus datos y preferencias al día.</p>
          </div>
        </div>
        {loading ? (
          <p className="account-page-status" role="status">Cargando tu perfil…</p>
        ) : profile ? (
          <form className="account-form" onSubmit={handleSubmit}>
            <div className="account-form-grid">
              <label>
                Nombre completo
                <input
                  autoComplete="name"
                  required
                  value={profile.nombre_completo}
                  onChange={(event) => setProfile({ ...profile, nombre_completo: event.target.value })}
                />
              </label>
              <label>
                Correo electrónico
                <input
                  autoComplete="email"
                  required
                  type="email"
                  value={profile.correo_electronico}
                  onChange={(event) => setProfile({ ...profile, correo_electronico: event.target.value })}
                />
              </label>
              <label>
                Teléfono
                <input
                  autoComplete="tel"
                  value={profile.telefono}
                  onChange={(event) => setProfile({ ...profile, telefono: event.target.value })}
                />
              </label>
              <label>
                Dirección de retorno predeterminada
                <input
                  autoComplete="street-address"
                  value={profile.direccion_retorno_predeterminada}
                  onChange={(event) => setProfile({
                    ...profile,
                    direccion_retorno_predeterminada: event.target.value,
                  })}
                />
              </label>
            </div>
            <section className="account-password-section" aria-labelledby="password-title">
              <h2 id="password-title">Cambiar contraseña <span>(opcional)</span></h2>
              <p>Para cambiarla, confirma tu contraseña actual.</p>
              <div className="account-form-grid">
                <label>
                  Contraseña actual
                  <input
                    autoComplete="current-password"
                    type="password"
                    value={currentPassword}
                    onChange={(event) => setCurrentPassword(event.target.value)}
                  />
                </label>
                <label>
                  Nueva contraseña
                  <input
                    autoComplete="new-password"
                    minLength={8}
                    type="password"
                    value={newPassword}
                    onChange={(event) => setNewPassword(event.target.value)}
                  />
                </label>
              </div>
            </section>
            {error && <p className="account-form-message is-error" role="alert">{error}</p>}
            {success && <p className="account-form-message is-success" role="status">{success}</p>}
            <button className="account-save-button" disabled={saving} type="submit">
              <Save size={16} aria-hidden="true" />
              {saving ? 'Guardando…' : 'Guardar cambios'}
            </button>
          </form>
        ) : !error ? (
          <p className="account-page-status" role="status">No se encontró tu perfil.</p>
        ) : (
          <p className="account-form-message is-error" role="alert">{error}</p>
        )}
      </main>
    </>
  )
}
