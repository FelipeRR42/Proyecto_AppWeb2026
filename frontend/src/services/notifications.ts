import { authenticatedFetch } from './reservations'

const NOTIFICATION_CHANGE_EVENT = 'mibus-notifications-change'

export type NotificationAudience =
  | { tipo: 'todos' }
  | { tipo: 'viaje'; id_viaje: string }
  | { tipo: 'fecha'; fecha: string }
  | { tipo: 'pasajeros'; ids_pasajeros?: number[] }

export type AppNotification = {
  id_notificacion: string
  id_admin: string
  nombre_admin: string
  titulo: string
  cuerpo: string
  fecha_creacion: string
  audiencia: NotificationAudience | null
  destinatarios: Array<{ id_pasajero: string; leido: boolean }>
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

function isRecipient(
  value: unknown,
): value is { id_pasajero: string; leido: boolean } {
  return isRecord(value) &&
    typeof value.id_pasajero === 'string' &&
    typeof value.leido === 'boolean'
}

function parseNotification(value: unknown): AppNotification {
  if (
    !isRecord(value) ||
    typeof value.id_notificacion !== 'string' ||
    typeof value.id_admin !== 'string' ||
    typeof value.nombre_admin !== 'string' ||
    typeof value.titulo !== 'string' ||
    typeof value.cuerpo !== 'string' ||
    typeof value.fecha_creacion !== 'string' ||
    !Array.isArray(value.destinatarios) ||
    !value.destinatarios.every(isRecipient)
  ) {
    throw new Error('La API devolvió una notificación con un formato inesperado.')
  }
  const audience = value.audiencia
  let parsedAudience: NotificationAudience | null = null
  if (audience !== null && audience !== undefined) {
    if (!isRecord(audience)) {
      throw new Error('La API devolvió una audiencia de notificación inválida.')
    }
    if (audience.tipo === 'todos') {
      parsedAudience = { tipo: 'todos' }
    } else if (audience.tipo === 'viaje' && typeof audience.id_viaje === 'string') {
      parsedAudience = { tipo: 'viaje', id_viaje: audience.id_viaje }
    } else if (audience.tipo === 'fecha' && typeof audience.fecha === 'string') {
      parsedAudience = { tipo: 'fecha', fecha: audience.fecha }
    } else if (audience.tipo === 'pasajeros') {
      const selectedIds = audience.ids_pasajeros
      if (
        selectedIds !== undefined &&
        (!Array.isArray(selectedIds) ||
          !selectedIds.every((id) => typeof id === 'number'))
      ) {
        throw new Error('La API devolvió una lista de pasajeros inválida.')
      }
      parsedAudience = {
        tipo: 'pasajeros',
        ...(Array.isArray(selectedIds) ? { ids_pasajeros: selectedIds } : {}),
      }
    } else {
      throw new Error('La API devolvió una audiencia de notificación inválida.')
    }
  }
  return {
    id_notificacion: value.id_notificacion,
    id_admin: value.id_admin,
    nombre_admin: value.nombre_admin,
    titulo: value.titulo,
    cuerpo: value.cuerpo,
    fecha_creacion: value.fecha_creacion,
    audiencia: parsedAudience,
    destinatarios: value.destinatarios,
  }
}

async function responseError(response: Response): Promise<string> {
  try {
    const body: unknown = await response.json()
    if (isRecord(body)) {
      const messages = Object.values(body)
        .flatMap((value) => Array.isArray(value) ? value : [value])
        .filter((value): value is string => typeof value === 'string')
      if (messages.length) return messages.join(' ')
    }
  } catch {
    // Keep the HTTP status when the response body is not JSON.
  }
  return `No se pudo completar la solicitud (HTTP ${response.status}).`
}

export async function listNotifications(): Promise<AppNotification[]> {
  const response = await authenticatedFetch('/notificaciones/', {
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) throw new Error(await responseError(response))
  const value: unknown = await response.json()
  if (!Array.isArray(value)) {
    throw new Error('La API devolvió una lista de notificaciones inválida.')
  }
  return value.map(parseNotification)
}

export async function getUnreadNotificationCount(): Promise<number> {
  const response = await authenticatedFetch('/notificaciones/sin-leer/', {
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) throw new Error(await responseError(response))
  const value: unknown = await response.json()
  if (
    !isRecord(value) ||
    typeof value.sin_leer !== 'number' ||
    !Number.isInteger(value.sin_leer) ||
    value.sin_leer < 0
  ) {
    throw new Error('La API devolvió una cantidad de notificaciones inválida.')
  }
  return value.sin_leer
}

export function announceNotificationChange(): void {
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new Event(NOTIFICATION_CHANGE_EVENT))
  }
}

export function subscribeToNotificationChanges(listener: () => void): () => void {
  if (typeof window === 'undefined') return () => undefined
  window.addEventListener(NOTIFICATION_CHANGE_EVENT, listener)
  return () => window.removeEventListener(NOTIFICATION_CHANGE_EVENT, listener)
}

export async function createNotification(payload: {
  titulo: string
  cuerpo: string
  audiencia: NotificationAudience
}): Promise<void> {
  const response = await authenticatedFetch('/notificaciones/', {
    method: 'POST',
    headers: {
      Accept: 'application/json',
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(payload),
  })
  if (!response.ok) throw new Error(await responseError(response))
}

export async function markNotificationRead(notificationId: string): Promise<void> {
  const response = await authenticatedFetch(
    `/notificaciones/${encodeURIComponent(notificationId)}/leer/`,
    { method: 'POST', headers: { Accept: 'application/json' } },
  )
  if (!response.ok) throw new Error(await responseError(response))
}
