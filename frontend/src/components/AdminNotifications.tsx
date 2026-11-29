import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { Bell, Send } from 'lucide-react'
import {
  createNotification,
  listNotifications,
  type AppNotification,
  type NotificationAudience,
} from '../services/notifications'
import type { AdminAccount } from '../services/admin'
import type { Trip } from '../types/trip'

type Props = {
  trips: Trip[]
  users: AdminAccount[]
}

const dateFormatter = new Intl.DateTimeFormat('es-CL', {
  dateStyle: 'medium',
  timeStyle: 'short',
})

function localDate(value: string) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return 'fecha por confirmar'
  return new Intl.DateTimeFormat('es-CL', { dateStyle: 'medium' }).format(date)
}

function audienceLabel(notification: AppNotification, trips: Trip[]) {
  const audience = notification.audiencia
  if (!audience) return `${notification.destinatarios.length} destinatario(s)`
  if (audience.tipo === 'todos') return 'Todos los pasajeros activos'
  if (audience.tipo === 'fecha') {
    const date = new Date(`${audience.fecha}T12:00:00`)
    const label = Number.isNaN(date.getTime())
      ? audience.fecha
      : new Intl.DateTimeFormat('es-CL', { dateStyle: 'medium' }).format(date)
    return `Pasajeros con reserva confirmada el ${label}`
  }
  if (audience.tipo === 'viaje') {
    const trip = trips.find((item) => item.id === audience.id_viaje)
    return trip
      ? `Pasajeros de ${trip.titulo} con reserva confirmada`
      : 'Pasajeros de un viaje con reserva confirmada'
  }
  return `${audience.ids_pasajeros?.length ?? 'Varios'} pasajero(s) seleccionados`
}

export default function AdminNotifications({ trips, users }: Props) {
  const [notifications, setNotifications] = useState<AppNotification[]>([])
  const [title, setTitle] = useState('')
  const [body, setBody] = useState('')
  const [audienceType, setAudienceType] = useState<
    'todos' | 'viaje' | 'fecha' | 'pasajeros'
  >('todos')
  const [tripId, setTripId] = useState('')
  const [date, setDate] = useState('')
  const [passengerIds, setPassengerIds] = useState<string[]>([])
  const [loading, setLoading] = useState(true)
  const [sending, setSending] = useState(false)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')

  const refresh = useCallback(async () => {
    try {
      setNotifications(await listNotifications())
      setError('')
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'No se pudieron cargar los avisos.')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setSuccess('')
    let audience: NotificationAudience
    if (audienceType === 'viaje') {
      if (!tripId) {
        setError('Selecciona el viaje al que se enviará el aviso.')
        return
      }
      audience = { tipo: 'viaje', id_viaje: tripId }
    } else if (audienceType === 'fecha') {
      if (!date) {
        setError('Selecciona la fecha del evento.')
        return
      }
      audience = { tipo: 'fecha', fecha: date }
    } else if (audienceType === 'pasajeros') {
      if (!passengerIds.length) {
        setError('Selecciona uno o más pasajeros.')
        return
      }
      audience = {
        tipo: 'pasajeros',
        ids_pasajeros: passengerIds.map(Number),
      }
    } else {
      audience = { tipo: 'todos' }
    }

    setSending(true)
    try {
      await createNotification({ titulo: title.trim(), cuerpo: body.trim(), audiencia: audience })
      setTitle('')
      setBody('')
      setSuccess('El aviso se envió dentro de la aplicación.')
      await refresh()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'No se pudo enviar el aviso.')
    } finally {
      setSending(false)
    }
  }

  return (
    <section className="admin-notifications">
      <div className="admin-page-heading">
        <div>
          <p className="admin-eyebrow">Comunicación</p>
          <h1>Notificaciones</h1>
          <p className="admin-page-subtitle">Envía avisos útiles en la aplicación, sin correo.</p>
        </div>
      </div>

      <div className="admin-notification-layout">
        <form className="admin-card admin-notification-form" onSubmit={submit}>
          <div className="admin-card-heading">
            <div>
              <p className="admin-eyebrow">Nuevo aviso</p>
              <h2>Elige a quién informar</h2>
            </div>
            <span className="admin-card-icon"><Bell size={18} aria-hidden="true" /></span>
          </div>
          <label>
            Título
            <input maxLength={200} required value={title} onChange={(event) => setTitle(event.target.value)} />
          </label>
          <label>
            Mensaje
            <textarea required rows={5} value={body} onChange={(event) => setBody(event.target.value)} />
          </label>
          <label>
            Destinatarios
            <select
              value={audienceType}
              onChange={(event) => setAudienceType(event.target.value as typeof audienceType)}
            >
              <option value="todos">Todos los pasajeros activos</option>
              <option value="viaje">Pasajeros de un viaje</option>
              <option value="fecha">Pasajeros que viajan en una fecha</option>
              <option value="pasajeros">Pasajeros seleccionados</option>
            </select>
          </label>
          {audienceType === 'viaje' && (
            <label>
              Viaje
              <select required value={tripId} onChange={(event) => setTripId(event.target.value)}>
                <option value="">Selecciona un viaje</option>
                {trips.map((trip) => (
                  <option key={trip.id} value={trip.id}>
                    {trip.titulo} · {localDate(trip.fecha_evento)}
                  </option>
                ))}
              </select>
            </label>
          )}
          {audienceType === 'pasajeros' && (
            <label>
              Pasajeros (usa Ctrl o Cmd para elegir varios)
              <select
                multiple
                required
                size={Math.min(6, Math.max(3, users.filter(
                  (user) => user.rol === 'pasajero' && !user.archivado,
                ).length))}
                value={passengerIds}
                onChange={(event) => setPassengerIds(
                  Array.from(event.target.selectedOptions, (option) => option.value),
                )}
              >
                {users
                  .filter((user) => user.rol === 'pasajero' && !user.archivado)
                  .map((user) => (
                    <option key={user.id} value={user.id}>
                      {user.nombre_completo} · {user.correo_electronico}
                    </option>
                  ))}
              </select>
            </label>
          )}
          {audienceType === 'fecha' && (
            <label>
              Fecha del evento
              <input required type="date" value={date} onChange={(event) => setDate(event.target.value)} />
            </label>
          )}
          <p className="admin-notification-hint">
            Los avisos por viaje o fecha se envían únicamente a pasajeros con una reserva confirmada.
          </p>
          {error && <p className="admin-form-message is-error" role="alert">{error}</p>}
          {success && <p className="admin-form-message is-success" role="status">{success}</p>}
          <button className="admin-primary-button" disabled={sending} type="submit">
            <Send size={15} aria-hidden="true" />
            {sending ? 'Enviando…' : 'Enviar notificación'}
          </button>
        </form>

        <section className="admin-card admin-notification-history">
          <div className="admin-card-heading">
            <div>
              <p className="admin-eyebrow">Historial</p>
              <h2>Avisos enviados</h2>
            </div>
            <span className="admin-count">{notifications.length}</span>
          </div>
          {loading ? (
            <p className="admin-empty">Cargando avisos…</p>
          ) : notifications.length ? (
            <div className="admin-notification-list">
              {notifications.map((notification) => {
                const dateValue = new Date(notification.fecha_creacion)
                return (
                  <article className="admin-notification-item" key={notification.id_notificacion}>
                    <div className="admin-notification-item-heading">
                      <strong>{notification.titulo}</strong>
                      <span>
                        {Number.isNaN(dateValue.getTime())
                          ? 'Fecha no disponible'
                          : dateFormatter.format(dateValue)}
                      </span>
                    </div>
                    <p>{notification.cuerpo}</p>
                    <small>{audienceLabel(notification, trips)}</small>
                  </article>
                )
              })}
            </div>
          ) : (
            <p className="admin-empty">Aún no se han enviado notificaciones.</p>
          )}
        </section>
      </div>
    </section>
  )
}
