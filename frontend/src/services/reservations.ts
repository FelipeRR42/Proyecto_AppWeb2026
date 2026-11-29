import { API_URL } from './trips'
import { clearSession, getCsrfToken, refreshAccessToken } from './auth'

export type PassengerDetails = {
  nombre_completo: string
  correo_electronico: string
  contrasenia: string
  direccion_retorno_predeterminada: string
  telefono: string
}

export type Reservation = {
  id_reserva: string
  estado: string
  bloqueado_hasta: string
}

export type ReservationDetails = Reservation & {
  id_viaje: string
  tipo_viaje: 'ida' | 'ida_vuelta'
  asientos_reservados: { num_asiento: number }[]
}

export type PassengerReservationHistoryItem = {
  id_reserva: string
  id_viaje: string | null
  fecha_reserva: string
  fecha_pago: string | null
  estado: string
  tipo_viaje: 'ida' | 'ida_vuelta'
  asientos_reservados: { num_asiento: number }[]
  monto_pagado: number | null
  costo_estimado: number | null
  viaje: {
    id_viaje: string
    titulo: string
    artista: string
    recinto: string
    origen: string
    destino: string
    fecha_evento: string | null
    fecha_salida: string | null
    fecha_retorno: string | null
  } | null
}

export type WebpayPayment = {
  token: string
  url: string
}

export async function authenticatedFetch(path: string, init: RequestInit): Promise<Response> {
  const send = async () => {
    const headers = new Headers(init.headers)
    if (!['GET', 'HEAD', 'OPTIONS', 'TRACE'].includes(init.method?.toUpperCase() ?? 'GET')) {
      headers.set('X-CSRFToken', await getCsrfToken())
    }
    return fetch(`${API_URL}${path}`, {
      ...init,
      credentials: 'include',
      headers,
    })
  }

  let response = await send()
  if (response.status !== 401) return response

  const refreshed = await refreshAccessToken()
  if (!refreshed) {
    clearSession()
    throw new Error('Tu sesión venció o ya no es válida. Inicia sesión nuevamente.')
  }

  response = await send()
  if (response.status === 401) {
    clearSession()
    throw new Error('Tu sesión venció o ya no es válida. Inicia sesión nuevamente.')
  }
  return response
}

async function getErrorMessage(response: Response): Promise<string> {
  const body = await response.text()

  if (body) {
    try {
      const data: unknown = JSON.parse(body)
      if (typeof data === 'object' && data !== null) {
        const values = Object.values(data as Record<string, unknown>)
          .flatMap((value) => Array.isArray(value) ? value : [value])
          .filter((value): value is string => typeof value === 'string')
        if (values.length > 0) return values.join(' ')
      }
    } catch {
      return body
    }
  }

  return `No se pudo completar la solicitud (HTTP ${response.status}).`
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

function isNullableDate(value: unknown): value is string | null | undefined {
  return value === null || value === undefined ||
    (typeof value === 'string' && !Number.isNaN(Date.parse(value)))
}

function isPassengerReservationHistoryItem(
  value: unknown,
): value is PassengerReservationHistoryItem {
  if (
    !isRecord(value) ||
    typeof value.id_reserva !== 'string' ||
    (typeof value.id_viaje !== 'string' && value.id_viaje !== null) ||
    typeof value.fecha_reserva !== 'string' ||
    Number.isNaN(Date.parse(value.fecha_reserva)) ||
    (typeof value.fecha_pago !== 'string' &&
      value.fecha_pago !== null &&
      value.fecha_pago !== undefined) ||
    typeof value.estado !== 'string' ||
    (value.tipo_viaje !== 'ida' && value.tipo_viaje !== 'ida_vuelta') ||
    !Array.isArray(value.asientos_reservados) ||
    !value.asientos_reservados.every(
      (seat) => isRecord(seat) && typeof seat.num_asiento === 'number',
    ) ||
    (typeof value.monto_pagado !== 'number' && value.monto_pagado !== null) ||
    (typeof value.costo_estimado !== 'number' && value.costo_estimado !== null)
  ) {
    return false
  }
  if (value.viaje === null) return true
  return isRecord(value.viaje) &&
    typeof value.viaje.id_viaje === 'string' &&
    typeof value.viaje.titulo === 'string' &&
    typeof value.viaje.artista === 'string' &&
    typeof value.viaje.recinto === 'string' &&
    typeof value.viaje.origen === 'string' &&
    typeof value.viaje.destino === 'string' &&
    isNullableDate(value.viaje.fecha_evento) &&
    isNullableDate(value.viaje.fecha_salida) &&
    isNullableDate(value.viaje.fecha_retorno)
}

export async function getPassengerReservationHistory(): Promise<
  PassengerReservationHistoryItem[]
> {
  const response = await authenticatedFetch('/reservas/historial/', {
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) throw new Error(await getErrorMessage(response))
  const data: unknown = await response.json()
  if (
    !Array.isArray(data) ||
    !data.every(isPassengerReservationHistoryItem)
  ) {
    throw new Error('Respuesta de historial inesperada.')
  }
  return data
}

async function postJson(path: string, payload: unknown): Promise<unknown> {
  const response = await authenticatedFetch(path, {
    method: 'POST',
    headers: {
      Accept: 'application/json',
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(payload),
  })

  if (!response.ok) {
    throw new Error(await getErrorMessage(response))
  }

  return response.json() as Promise<unknown>
}

export async function createReservation(payload: {
  id_viaje: string
  tipo_viaje: 'ida' | 'ida_vuelta'
  asientos: number[]
  direccion_retorno: string | null
}): Promise<Reservation> {
  const response = await postJson('/reservas/', payload)
  if (
    typeof response !== 'object' ||
    response === null ||
    !('id_reserva' in response) ||
    typeof response.id_reserva !== 'string' ||
    !('estado' in response) ||
    typeof response.estado !== 'string' ||
    !('bloqueado_hasta' in response) ||
    typeof response.bloqueado_hasta !== 'string'
  ) {
    throw new Error('La API devolvió una respuesta de reserva con un formato inesperado.')
  }
  if (Number.isNaN(Date.parse(response.bloqueado_hasta))) {
    throw new Error('La API devolvió un vencimiento de bloqueo inválido.')
  }
  return {
    id_reserva: response.id_reserva,
    estado: response.estado,
    bloqueado_hasta: response.bloqueado_hasta,
  }
}

export async function getReservationDetails(reservationId: string): Promise<ReservationDetails> {
  const response = await authenticatedFetch(
    `/reservas/${encodeURIComponent(reservationId)}/`,
    { headers: { Accept: 'application/json' } },
  )
  if (!response.ok) throw new Error(await getErrorMessage(response))

  const data: unknown = await response.json()
  if (
    typeof data !== 'object' ||
    data === null ||
    !('id_reserva' in data) ||
    data.id_reserva !== reservationId ||
    !('id_viaje' in data) ||
    typeof data.id_viaje !== 'string' ||
    !('estado' in data) ||
    typeof data.estado !== 'string' ||
    !('tipo_viaje' in data) ||
    (data.tipo_viaje !== 'ida' && data.tipo_viaje !== 'ida_vuelta') ||
    !('asientos_reservados' in data) ||
    !Array.isArray(data.asientos_reservados) ||
    !data.asientos_reservados.every(
      (seat) =>
        typeof seat === 'object' &&
        seat !== null &&
        'num_asiento' in seat &&
        typeof seat.num_asiento === 'number',
    ) ||
    !('bloqueado_hasta' in data) ||
    (data.bloqueado_hasta !== null &&
      typeof data.bloqueado_hasta !== 'string')
  ) {
    throw new Error('La API devolvió una respuesta de reserva con un formato inesperado.')
  }

  if (
    data.bloqueado_hasta !== null &&
    Number.isNaN(Date.parse(data.bloqueado_hasta))
  ) {
    throw new Error('La API devolvió un vencimiento de bloqueo inválido.')
  }

  return {
    id_reserva: data.id_reserva,
    id_viaje: data.id_viaje,
    estado: data.estado,
    tipo_viaje: data.tipo_viaje,
    asientos_reservados: data.asientos_reservados.map((seat) => ({
      num_asiento: seat.num_asiento,
    })),
    bloqueado_hasta: data.bloqueado_hasta ?? '',
  }
}

export async function initiateWebpayPayment(reservationId: string): Promise<WebpayPayment> {
  const response = await postJson(
    `/reservas/${encodeURIComponent(reservationId)}/pago/webpay/`,
    {},
  )
  if (
    typeof response !== 'object' ||
    response === null ||
    !('token' in response) ||
    typeof response.token !== 'string' ||
    !('url' in response) ||
    typeof response.url !== 'string'
  ) {
    throw new Error('La API devolvió una respuesta de pago con un formato inesperado.')
  }
  return { token: response.token, url: response.url }
}

export async function cancelReservation(reservationId: string): Promise<void> {
  const response = await authenticatedFetch(
    `/reservas/${encodeURIComponent(reservationId)}/cancelar/`,
    {
      method: 'POST',
      headers: { Accept: 'application/json' },
    },
  )

  if (!response.ok) {
    throw new Error(await getErrorMessage(response))
  }
}
