import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { CalendarDays, Clock3, MapPin, RefreshCw, Save, Ticket, UserRound } from 'lucide-react'
import SiteHeader from './SiteHeader'
import {
  getCurrentPassengerProfile,
  saveSession,
  updateCurrentPassengerProfile,
  type PassengerProfile,
} from '../services/auth'
import { useSessionUser } from '../hooks/useSessionUser'
import {
  getPassengerReservationHistory,
  type PassengerReservationHistoryItem,
} from '../services/reservations'

const dateFormatter = new Intl.DateTimeFormat('es-CL', {
  dateStyle: 'medium',
  timeStyle: 'short',
})

const moneyFormatter = new Intl.NumberFormat('es-CL', {
  style: 'currency',
  currency: 'CLP',
  maximumFractionDigits: 0,
})

function formatDate(value: string | null | undefined): string {
  if (!value) return 'Por confirmar'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? 'Por confirmar' : dateFormatter.format(date)
}

function reservationStatus(state: string): string {
  const labels: Record<string, string> = {
    pendiente: 'Pendiente de pago',
    confirmada: 'Confirmada',
    cancelada: 'Cancelada',
    vencida: 'Vencida',
  }
  return labels[state] ?? 'En revisión'
}

function ReservationHistoryCard({
  reservation,
}: {
  reservation: PassengerReservationHistoryItem
}) {
  const trip = reservation.viaje
  const amount = reservation.monto_pagado ?? reservation.costo_estimado
  const amountLabel = reservation.monto_pagado !== null
    ? 'Pagado'
    : reservation.costo_estimado !== null
      ? 'Total estimado'
      : 'Costo'

  return (
    <article className="reservation-history-card">
      <div className="reservation-history-card-heading">
        <div>
          <p className="reservation-history-eyebrow">Reserva realizada el {formatDate(reservation.fecha_reserva)}</p>
          <h3>{trip?.titulo || 'Viaje'}</h3>
          {trip?.artista && <p className="reservation-history-artist">{trip.artista}</p>}
        </div>
        <span className={`reservation-status is-${reservation.estado}`}>
          {reservationStatus(reservation.estado)}
        </span>
      </div>
      <div className="reservation-history-details">
        <span>
          <CalendarDays size={15} aria-hidden="true" />
          <span><strong>Salida</strong>{formatDate(trip?.fecha_salida)}</span>
        </span>
        <span>
          <Clock3 size={15} aria-hidden="true" />
          <span><strong>Evento</strong>{formatDate(trip?.fecha_evento)}</span>
        </span>
        <span>
          <MapPin size={15} aria-hidden="true" />
          <span><strong>Recinto</strong>{trip?.recinto || 'Por confirmar'}</span>
        </span>
        <span>
          <Ticket size={15} aria-hidden="true" />
          <span>
            <strong>Asientos</strong>
            {reservation.asientos_reservados.length
              ? reservation.asientos_reservados.map((seat) => seat.num_asiento).join(', ')
              : 'No asignados'}
          </span>
        </span>
      </div>
      <div className="reservation-history-footer">
        <span>
          {reservation.tipo_viaje === 'ida_vuelta' ? 'Ida y vuelta' : 'Solo ida'}
          {trip?.origen && trip.destino ? ` · ${trip.origen} → ${trip.destino}` : ''}
          {reservation.fecha_pago ? ` · Pagado el ${formatDate(reservation.fecha_pago)}` : ''}
        </span>
        <strong>
          {amount === null ? 'Sin cobro registrado' : `${amountLabel}: ${moneyFormatter.format(amount)}`}
        </strong>
      </div>
    </article>
  )
}

export default function PassengerProfilePage() {
  const sessionUser = useSessionUser()
  const [profile, setProfile] = useState<PassengerProfile | null>(null)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [reservations, setReservations] = useState<PassengerReservationHistoryItem[]>([])
  const [reservationsLoading, setReservationsLoading] = useState(true)
  const [reservationsError, setReservationsError] = useState('')

  const loadReservationHistory = useCallback(async () => {
    setReservationsLoading(true)
    setReservationsError('')
    try {
      setReservations(await getPassengerReservationHistory())
    } catch {
      setReservationsError(
        'No pudimos cargar tus reservas. Inténtalo nuevamente.',
      )
    } finally {
      setReservationsLoading(false)
    }
  }, [])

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
    void loadReservationHistory()
  }, [sessionUser, loadReservationHistory])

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
          <>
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
            <section className="reservation-history" aria-labelledby="reservation-history-title">
              <div className="reservation-history-heading">
                <div>
                  <p className="section-kicker">Tus viajes</p>
                  <h2 id="reservation-history-title">Historial de reservas</h2>
                  <p>Consulta tus próximos viajes y reservas anteriores.</p>
                </div>
                {!reservationsLoading && (
                  <span className="reservation-history-count">{reservations.length}</span>
                )}
              </div>
              {reservationsLoading ? (
                <p className="account-page-status" role="status">Cargando tus reservas…</p>
              ) : reservationsError ? (
                <div className="reservation-history-error" role="alert">
                  <p>{reservationsError}</p>
                  <button type="button" onClick={() => void loadReservationHistory()}>
                    <RefreshCw size={14} aria-hidden="true" /> Reintentar
                  </button>
                </div>
              ) : reservations.length ? (
                <div className="reservation-history-list">
                  {reservations.map((reservation) => (
                    <ReservationHistoryCard
                      key={reservation.id_reserva}
                      reservation={reservation}
                    />
                  ))}
                </div>
              ) : (
                <div className="reservation-history-empty">
                  <Ticket size={22} aria-hidden="true" />
                  <h3>Aún no tienes reservas</h3>
                  <p>Cuando reserves un viaje, aparecerá aquí con sus detalles.</p>
                </div>
              )}
            </section>
          </>
        ) : !error ? (
          <p className="account-page-status" role="status">No se encontró tu perfil.</p>
        ) : (
          <p className="account-form-message is-error" role="alert">{error}</p>
        )}
      </main>
    </>
  )
}
