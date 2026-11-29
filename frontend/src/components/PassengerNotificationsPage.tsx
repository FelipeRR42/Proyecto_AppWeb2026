import { useCallback, useEffect, useState } from 'react'
import { Bell, Check, RefreshCw } from 'lucide-react'
import SiteHeader from './SiteHeader'
import {
  announceNotificationChange,
  listNotifications,
  markNotificationRead,
  type AppNotification,
} from '../services/notifications'
import { useSessionUser } from '../hooks/useSessionUser'

const dateFormatter = new Intl.DateTimeFormat('es-CL', {
  dateStyle: 'medium',
  timeStyle: 'short',
})

export default function PassengerNotificationsPage() {
  const sessionUser = useSessionUser()
  const [notifications, setNotifications] = useState<AppNotification[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [updatingId, setUpdatingId] = useState<string | null>(null)

  const loadNotifications = useCallback(async () => {
    setError('')
    try {
      setNotifications(await listNotifications())
    } catch {
      setError('No pudimos cargar tus avisos. Revisa tu conexión e inténtalo nuevamente.')
    } finally {
      setLoading(false)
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
    void loadNotifications()
  }, [sessionUser, loadNotifications])

  async function markAsRead(notification: AppNotification) {
    setUpdatingId(notification.id_notificacion)
    setError('')
    try {
      await markNotificationRead(notification.id_notificacion)
      setNotifications((current) => current.map((item) =>
        item.id_notificacion === notification.id_notificacion
          ? {
              ...item,
              destinatarios: item.destinatarios.map((recipient) => ({
                ...recipient,
                leido: true,
              })),
            }
          : item,
      ))
      announceNotificationChange()
    } catch {
      setError('No se pudo actualizar este aviso. Inténtalo nuevamente.')
    } finally {
      setUpdatingId(null)
    }
  }

  return (
    <>
      <SiteHeader />
      <main className="account-page notifications-page">
        <div className="account-page-heading">
          <span className="account-page-icon"><Bell size={20} aria-hidden="true" /></span>
          <div>
            <p className="section-kicker">Avisos de MiTransporte</p>
            <h1 className="page-title">Notificaciones</h1>
            <p className="account-page-intro">Mensajes importantes sobre tus viajes, dentro de la aplicación.</p>
          </div>
          <button
            className="notification-refresh"
            disabled={loading}
            onClick={() => {
              setLoading(true)
              void loadNotifications()
            }}
            type="button"
          >
            <RefreshCw size={15} aria-hidden="true" /> Actualizar
          </button>
        </div>
        {error && <p className="account-form-message is-error" role="alert">{error}</p>}
        {loading ? (
          <p className="account-page-status" role="status">Cargando notificaciones…</p>
        ) : error && notifications.length === 0 ? (
          <div className="notification-empty">
            <Bell size={23} aria-hidden="true" />
            <h2>No pudimos cargar los avisos</h2>
            <p>Usa “Actualizar” para intentarlo de nuevo.</p>
          </div>
        ) : notifications.length ? (
          <div className="notification-list">
            {notifications.map((notification) => {
              const isRead = notification.destinatarios[0]?.leido ?? false
              const date = new Date(notification.fecha_creacion)
              return (
                <article
                  className={`notification-card${isRead ? '' : ' is-unread'}`}
                  key={notification.id_notificacion}
                >
                  <div className="notification-card-heading">
                    <span className="notification-unread-dot" aria-hidden="true" />
                    <div>
                      <h2>{notification.titulo}</h2>
                      <p>
                        {Number.isNaN(date.getTime())
                          ? 'Fecha no disponible'
                          : dateFormatter.format(date)}
                        {' · MiTransporte'}
                      </p>
                    </div>
                    {!isRead && <span className="notification-new-label">Nueva</span>}
                  </div>
                  <p className="notification-body">{notification.cuerpo}</p>
                  {!isRead && (
                    <button
                      className="notification-read-button"
                      disabled={updatingId === notification.id_notificacion}
                      onClick={() => void markAsRead(notification)}
                      type="button"
                    >
                      <Check size={15} aria-hidden="true" />
                      {updatingId === notification.id_notificacion ? 'Guardando…' : 'Marcar como leída'}
                    </button>
                  )}
                </article>
              )
            })}
          </div>
        ) : (
          <div className="notification-empty">
            <Bell size={23} aria-hidden="true" />
            <h2>Estás al día</h2>
            <p>Cuando haya avisos importantes para tus viajes, aparecerán aquí.</p>
          </div>
        )}
      </main>
    </>
  )
}
