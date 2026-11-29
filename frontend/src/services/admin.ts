import { authenticatedFetch } from './reservations'
import type { Trip } from '../types/trip'

export type AdminAccount = {
  id: string
  nombre_completo: string
  correo_electronico: string
  rol: string
  archivado: boolean
  perfil_pasajero?: { telefono?: string } | null
}

export type AdminVehicle = {
  id: string
  patente: string
  modelo: string
  capacidad_maxima: number
}

export type AdminReservation = {
  id_reserva: string
  id_pasajero: string | null
  id_viaje: string | null
  estado: string
  tipo_viaje: string
  asientos_reservados: Array<{ num_asiento: number }>
  monto_pagado: number | null
  fecha_pago: string | null
}

export type AdminData = {
  trips: Trip[]
  users: AdminAccount[]
  reservations: AdminReservation[]
  vehicles: AdminVehicle[]
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

async function request(path: string, init: RequestInit = {}): Promise<unknown> {
  const response = await authenticatedFetch(path, {
    ...init,
    headers: new Headers({
      Accept: 'application/json',
      ...(init.headers ? Object.fromEntries(new Headers(init.headers).entries()) : {}),
    }),
  })

  if (!response.ok) {
    let message = `No se pudo completar la solicitud (HTTP ${response.status}).`
    try {
      const body: unknown = await response.json()
      if (isRecord(body)) {
        const messages = Object.values(body)
          .flatMap((value) => Array.isArray(value) ? value : [value])
          .filter((value): value is string => typeof value === 'string')
        if (messages.length) message = messages.join(' ')
      }
    } catch {
      // Keep the HTTP status message when the server does not return JSON.
    }
    throw new Error(message)
  }
  if (response.status === 204) return null
  return response.json() as Promise<unknown>
}

function requireArray<T>(
  value: unknown,
  isItem: (item: unknown) => item is T,
  label: string,
): T[] {
  if (!Array.isArray(value) || !value.every(isItem)) {
    throw new Error(`La API devolvió una respuesta de ${label} con un formato inesperado.`)
  }
  return value
}

function isAdminAccount(value: unknown): value is AdminAccount {
  return isRecord(value) &&
    typeof value.id === 'string' &&
    typeof value.nombre_completo === 'string' &&
    typeof value.correo_electronico === 'string' &&
    typeof value.rol === 'string' &&
    typeof value.archivado === 'boolean'
}

function isVehicle(value: unknown): value is AdminVehicle {
  return isRecord(value) &&
    typeof value.id === 'string' &&
    typeof value.patente === 'string' &&
    typeof value.modelo === 'string' &&
    typeof value.capacidad_maxima === 'number'
}

function isReservation(value: unknown): value is AdminReservation {
  return isRecord(value) &&
    typeof value.id_reserva === 'string' &&
    (typeof value.id_pasajero === 'string' || value.id_pasajero === null) &&
    (typeof value.id_viaje === 'string' || value.id_viaje === null) &&
    typeof value.estado === 'string' &&
    typeof value.tipo_viaje === 'string' &&
    Array.isArray(value.asientos_reservados) &&
    value.asientos_reservados.every(
      (seat) => isRecord(seat) && typeof seat.num_asiento === 'number',
    ) &&
    (typeof value.monto_pagado === 'number' || value.monto_pagado === null) &&
    (typeof value.fecha_pago === 'string' || value.fecha_pago === null)
}

function isTrip(value: unknown): value is Trip {
  return isRecord(value) &&
    typeof value.id === 'string' &&
    typeof value.titulo === 'string' &&
    typeof value.artista === 'string' &&
    typeof value.recinto === 'string' &&
    typeof value.descripcion === 'string' &&
    typeof value.origen === 'string' &&
    typeof value.destino === 'string' &&
    typeof value.fecha_evento === 'string' &&
    typeof value.fecha_salida === 'string' &&
    typeof value.fecha_retorno === 'string' &&
    typeof value.precio_ida === 'number' &&
    typeof value.precio_ida_y_vuelta === 'number' &&
    typeof value.estado === 'string' &&
    ['programado', 'lleno', 'finalizado', 'cancelado'].includes(value.estado) &&
    (value.asientos === undefined ||
      (Array.isArray(value.asientos) &&
        value.asientos.every(
          (seat) => isRecord(seat) &&
            typeof seat.num_asiento === 'number' &&
            typeof seat.estado === 'string',
        )))
}

export async function getAdminData(): Promise<AdminData> {
  const [tripResponse, userResponse, reservationResponse, vehicleResponse] = await Promise.all([
    request('/viajes/?orden=fecha'),
    request('/usuarios/'),
    request('/reservas/'),
    request('/vehiculos/'),
  ])
  return {
    trips: requireArray(tripResponse, isTrip, 'viajes'),
    users: requireArray(userResponse, isAdminAccount, 'usuarios'),
    reservations: requireArray(reservationResponse, isReservation, 'reservas'),
    vehicles: requireArray(vehicleResponse, isVehicle, 'vehículos'),
  }
}

export async function createAdministrator(payload: {
  nombre_completo: string
  correo_electronico: string
  contrasenia: string
}): Promise<void> {
  await request('/administradores/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      ...payload,
      fecha_contratacion: new Date().toISOString().slice(0, 10),
    }),
  })
}

export async function createTrip(formData: FormData): Promise<void> {
  await request('/viajes/', { method: 'POST', body: formData })
}

export async function cancelTrip(tripId: string): Promise<void> {
  await request(`/viajes/${encodeURIComponent(tripId)}/`, { method: 'DELETE' })
}
