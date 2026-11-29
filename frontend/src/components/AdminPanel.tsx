import { useCallback, useEffect, useMemo, useState, type DragEvent, type FormEvent } from 'react'
import {
  Activity,
  ArrowLeft,
  ArrowRight,
  Bell,
  BusFront,
  CalendarDays,
  Check,
  CircleDollarSign,
  CircleX,
  Clock3,
  ImagePlus,
  LayoutDashboard,
  MapPin,
  Plus,
  RefreshCw,
  Ticket,
  Users,
  X,
} from 'lucide-react'
import {
  createAdministrator,
  cancelTrip,
  createTrip,
  getAdminData,
  type AdminAccount,
  type AdminData,
  type AdminReservation,
  type AdminVehicle,
} from '../services/admin'
import AdminNotifications from './AdminNotifications'
import { logoutSession } from '../services/auth'
import { useSessionUser } from '../hooks/useSessionUser'
import type { Trip, TripSeat } from '../types/trip'

type AdminView = 'dashboard' | 'trips' | 'publish' | 'monitor' | 'notifications'

const cities = [
  'Santiago',
  'Valparaíso',
  'Viña del Mar',
  'Concepción',
  'Rancagua',
  'Talca',
  'Chillán',
  'Temuco',
  'Valdivia',
  'Puerto Montt',
]

const money = new Intl.NumberFormat('es-CL', {
  style: 'currency',
  currency: 'CLP',
  maximumFractionDigits: 0,
})

const dateFormatter = new Intl.DateTimeFormat('es-CL', {
  day: '2-digit',
  month: 'short',
  year: 'numeric',
})

function formatDate(value: string) {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? 'Fecha por confirmar' : dateFormatter.format(date)
}

function formatTime(value: string) {
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? '--:--'
    : new Intl.DateTimeFormat('es-CL', { hour: '2-digit', minute: '2-digit' }).format(date)
}

function confirmedSeats(reservations: AdminReservation[], tripId?: string) {
  return reservations
    .filter((reservation) =>
      reservation.estado === 'confirmada' && (!tripId || reservation.id_viaje === tripId),
    )
    .reduce((count, reservation) => count + reservation.asientos_reservados.length, 0)
}

function seatState(trip: Trip) {
  const seats = trip.asientos ?? []
  return {
    occupied: seats.filter((seat) => seat.estado === 'ocupado').length,
    blocked: seats.filter((seat) => seat.estado === 'bloqueado').length,
    available: seats.filter((seat) => seat.estado === 'disponible').length,
    total: seats.length,
  }
}

function occupancyTone(percent: number) {
  if (percent >= 90) return 'red'
  if (percent >= 70) return 'amber'
  return 'green'
}

function occupancyLabel(percent: number) {
  if (percent >= 100) return { text: 'Agotado', tone: 'red' }
  if (percent >= 80) return { text: 'Casi lleno', tone: 'amber' }
  return { text: 'Disponible', tone: 'green' }
}

function sortUpcoming(trips: Trip[]) {
  return [...trips]
    .filter((trip) => ['programado', 'lleno'].includes(trip.estado) && new Date(trip.fecha_salida) >= new Date())
    .sort((left, right) => Date.parse(left.fecha_salida) - Date.parse(right.fecha_salida))
}

function useTripsData(view: AdminView) {
  const [data, setData] = useState<AdminData | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(async (showLoading = false) => {
    if (showLoading) setLoading(true)
    try {
      const result = await getAdminData()
      setData(result)
      setError(null)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'No se pudieron cargar los datos.')
    } finally {
      if (showLoading) setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refresh(true)
  }, [refresh])

  useEffect(() => {
    if (view !== 'monitor') return
    void refresh()
    const timer = window.setInterval(() => void refresh(), 5000)
    return () => window.clearInterval(timer)
  }, [refresh, view])

  return { data, loading, error, refresh }
}

function TripTable({
  trips,
  reservations,
  onMonitor,
  onCancelTrip,
  cancellingTripId,
}: {
  trips: Trip[]
  reservations: AdminReservation[]
  onMonitor: (tripId: string) => void
  onCancelTrip?: (trip: Trip) => void
  cancellingTripId?: string | null
}) {
  if (!trips.length) {
    return <div className="admin-empty">Todavía no hay próximos viajes publicados.</div>
  }

  return (
    <div className="admin-table-scroll">
      <table className="admin-trip-table">
        <thead>
          <tr>
            <th>Concierto</th>
            <th>Fecha</th>
            <th>Ocupación</th>
            <th>Precio</th>
            <th>Estado</th>
            <th>Acciones</th>
          </tr>
        </thead>
        <tbody>
          {trips.map((trip) => {
            const seats = seatState(trip)
            const occupied = trip.estado === 'lleno'
              ? seats.total
              : Math.max(seats.occupied, confirmedSeats(reservations, trip.id))
            const percentage = trip.estado === 'lleno'
              ? 100
              : seats.total ? Math.min(100, Math.round((occupied / seats.total) * 100)) : 0
            const status = occupancyLabel(percentage)
            return (
              <tr key={trip.id}>
                <td>
                  <strong>{trip.artista}</strong>
                  <span className="admin-cell-subtitle">{trip.recinto}</span>
                </td>
                <td>{formatDate(trip.fecha_salida)}</td>
                <td>
                  <div className="admin-occupancy">
                    <div className="admin-progress-track">
                      <span
                        className={`admin-progress-fill is-${occupancyTone(percentage)}`}
                        style={{ width: `${percentage}%` }}
                      />
                    </div>
                    <span>{occupied}/{seats.total}</span>
                  </div>
                </td>
                <td>{money.format(trip.precio_ida)}</td>
                <td><span className={`admin-badge is-${status.tone}`}>{status.text}</span></td>
                <td>
                  <button className="admin-text-button" onClick={() => onMonitor(trip.id)}>
                    Monitor <ArrowRight size={14} aria-hidden="true" />
                  </button>
                  {onCancelTrip && (
                    <button
                      className="admin-text-button admin-cancel-trip-button"
                      type="button"
                      disabled={cancellingTripId === trip.id}
                      aria-label={`Cancelar viaje ${trip.titulo}`}
                      onClick={() => onCancelTrip(trip)}
                    >
                      <CircleX size={14} aria-hidden="true" />
                      {cancellingTripId === trip.id ? 'Cancelando…' : 'Cancelar'}
                    </button>
                  )}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

function AdminsCard({ admins }: { admins: AdminAccount[] }) {
  return (
    <section className="admin-card admin-admins-card">
      <div className="admin-card-heading">
        <div>
          <p className="admin-eyebrow">Acceso al panel</p>
          <h2>Administradores</h2>
        </div>
        <span className="admin-count">{admins.length}</span>
      </div>
      <div className="admin-admin-list">
        {admins.length ? admins.map((admin) => (
          <div className="admin-user-row" key={admin.id}>
            <span className="admin-avatar">{admin.nombre_completo.trim().charAt(0).toUpperCase()}</span>
            <span className="admin-user-copy">
              <strong>{admin.nombre_completo}</strong>
              <span>{admin.correo_electronico}</span>
            </span>
            <span className={`admin-badge ${admin.archivado ? 'is-gray' : 'is-green'}`}>
              {admin.archivado ? 'Inactivo' : 'Activo'}
            </span>
          </div>
        )) : <div className="admin-empty">No se encontraron cuentas.</div>}
      </div>
    </section>
  )
}

function Dashboard({
  data,
  onPublish,
  onTrips,
  onMonitor,
  onRefresh,
}: {
  data: AdminData
  onPublish: () => void
  onTrips: () => void
  onMonitor: (tripId: string) => void
  onRefresh: () => void
}) {
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)
  const [success, setSuccess] = useState(false)

  const upcoming = useMemo(() => sortUpcoming(data.trips), [data.trips])
  const activeTrips = upcoming.length
  const passengers = confirmedSeats(data.reservations)
  const occupancy = upcoming.filter((trip) => seatState(trip).total > 0)
  const average = occupancy.length
    ? Math.round(occupancy.reduce((total, trip) => {
      const seats = seatState(trip)
      return total + (Math.max(
        seats.occupied,
        trip.estado === 'lleno' ? seats.total : confirmedSeats(data.reservations, trip.id),
      ) / seats.total) * 100
    }, 0) / occupancy.length)
    : 0
  const now = new Date()
  const income = data.reservations
    .filter((reservation) => {
      if (!reservation.monto_pagado || !reservation.fecha_pago) return false
      const date = new Date(reservation.fecha_pago)
      return date.getFullYear() === now.getFullYear() && date.getMonth() === now.getMonth()
    })
    .reduce((total, reservation) => total + (reservation.monto_pagado ?? 0), 0)

  async function submitAdmin(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setSubmitting(true)
    setFormError(null)
    setSuccess(false)
    try {
      await createAdministrator({
        nombre_completo: name.trim(),
        correo_electronico: email.trim(),
        contrasenia: password,
      })
      setName('')
      setEmail('')
      setPassword('')
      setSuccess(true)
      onRefresh()
    } catch (reason) {
      setFormError(reason instanceof Error ? reason.message : 'No se pudo agregar al administrador.')
    } finally {
      setSubmitting(false)
    }
  }

  const metrics = [
    { label: 'Viajes activos', value: activeTrips, note: 'Próximos', icon: BusFront, tone: 'blue' },
    { label: 'Pasajeros totales', value: passengers, note: 'Confirmados', icon: Users, tone: 'violet' },
    { label: 'Ocupación promedio', value: `${average}%`, note: 'En viajes activos', icon: Ticket, tone: 'green' },
    { label: 'Ingresos del mes', value: money.format(income), note: 'Pagos confirmados', icon: CircleDollarSign, tone: 'amber' },
  ]

  return (
    <>
      <div className="admin-page-heading">
        <div>
          <p className="admin-eyebrow">Vista general</p>
          <h1>Dashboard</h1>
          <p className="admin-page-subtitle">Resumen de operaciones</p>
        </div>
        <button className="admin-button admin-button-green" onClick={onPublish}>
          <Plus size={17} aria-hidden="true" /> Publicar viaje
        </button>
      </div>

      <section className="admin-metric-grid" aria-label="Resumen de métricas">
        {metrics.map(({ label, value, note, icon: Icon, tone }) => (
          <article className="admin-card admin-metric-card" key={label}>
            <div className="admin-metric-top">
              <span className={`admin-metric-icon is-${tone}`}><Icon size={19} aria-hidden="true" /></span>
              <span className="admin-metric-note">{note}</span>
            </div>
            <strong className="admin-metric-value">{value}</strong>
            <span className="admin-metric-label">{label}</span>
          </article>
        ))}
      </section>

      <section className="admin-admin-grid">
        <AdminsCard admins={data.users.filter((user) => user.rol === 'administrador')} />
        <section className="admin-card admin-add-admin-card">
          <div className="admin-card-heading">
            <div>
              <p className="admin-eyebrow">Control de acceso</p>
              <h2>Agregar administrador</h2>
            </div>
          </div>
          <form className="admin-form admin-admin-form" onSubmit={(event) => void submitAdmin(event)}>
            <label>
              <span>Nombre</span>
              <input required maxLength={200} value={name} onChange={(event) => setName(event.target.value)} />
            </label>
            <label>
              <span>Correo electrónico</span>
              <input required type="email" autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} />
            </label>
            <label>
              <span>Contraseña <small>(mínimo 8 caracteres)</small></span>
              <input required type="password" minLength={8} autoComplete="new-password" value={password} onChange={(event) => setPassword(event.target.value)} />
            </label>
            {formError && <p className="admin-form-message is-error" role="alert">{formError}</p>}
            {success && <p className="admin-form-message is-success" role="status">Administrador agregado correctamente.</p>}
            <button className="admin-button admin-button-green admin-button-full" disabled={submitting}>
              {submitting ? 'Agregando…' : 'Agregar administrador'}
            </button>
          </form>
        </section>
      </section>

      <section className="admin-card admin-trips-card">
        <div className="admin-card-heading">
          <div>
            <p className="admin-eyebrow">Actividad próxima</p>
            <h2>Próximos viajes</h2>
          </div>
          <button className="admin-link-button" onClick={onTrips}>Ver todos <ArrowRight size={15} aria-hidden="true" /></button>
        </div>
        <TripTable trips={upcoming.slice(0, 5)} reservations={data.reservations} onMonitor={onMonitor} />
      </section>
    </>
  )
}

function TripsView({
  data,
  onMonitor,
  onPublish,
  onRefresh,
}: {
  data: AdminData
  onMonitor: (tripId: string) => void
  onPublish: () => void
  onRefresh: () => Promise<void>
}) {
  const upcoming = sortUpcoming(data.trips)
  const [cancellingTripId, setCancellingTripId] = useState<string | null>(null)
  const [actionMessage, setActionMessage] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)

  async function handleCancelTrip(trip: Trip) {
    const confirmed = window.confirm(
      `¿Cancelar "${trip.titulo}"? Se avisará a quienes compraron y se registrará un reembolso simulado en un plazo de hasta 15 días. No se realizará una devolución real en Transbank.`,
    )
    if (!confirmed) return

    setCancellingTripId(trip.id)
    setActionMessage(null)
    setActionError(null)
    try {
      await cancelTrip(trip.id)
      await onRefresh()
      setActionMessage('Viaje cancelado. Se notificó a sus pasajeros con compras confirmadas.')
    } catch (reason) {
      setActionError(reason instanceof Error ? reason.message : 'No se pudo cancelar el viaje.')
    } finally {
      setCancellingTripId(null)
    }
  }

  return (
    <>
      <div className="admin-page-heading">
        <div>
          <p className="admin-eyebrow">Operaciones</p>
          <h1>Viajes</h1>
          <p className="admin-page-subtitle">Publicaciones y ocupación de tus próximos viajes</p>
        </div>
        <button className="admin-button admin-button-green" onClick={onPublish}>
          <Plus size={17} aria-hidden="true" /> Publicar viaje
        </button>
      </div>
      <section className="admin-card admin-trips-card">
        <div className="admin-card-heading">
          <div><h2>Próximos viajes</h2><p className="admin-card-subtitle">{upcoming.length} viajes programados</p></div>
        </div>
        {actionMessage && <p className="admin-form-message is-success" role="status">{actionMessage}</p>}
        {actionError && <p className="admin-form-message is-error" role="alert">{actionError}</p>}
        <TripTable
          trips={upcoming}
          reservations={data.reservations}
          onMonitor={onMonitor}
          onCancelTrip={(trip) => void handleCancelTrip(trip)}
          cancellingTripId={cancellingTripId}
        />
      </section>
    </>
  )
}

function UploadArea({
  image,
  onChange,
}: {
  image: File | null
  onChange: (file: File | null, error?: string) => void
}) {
  const [previewUrl, setPreviewUrl] = useState<string | null>(null)
  const [dragging, setDragging] = useState(false)

  useEffect(() => {
    if (!image) {
      setPreviewUrl(null)
      return
    }
    const url = URL.createObjectURL(image)
    setPreviewUrl(url)
    return () => URL.revokeObjectURL(url)
  }, [image])

  function chooseFile(file?: File) {
    if (!file) return
    if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) {
      onChange(null, 'Elige una imagen JPG, PNG o WEBP.')
      return
    }
    if (file.size > 5 * 1024 * 1024) {
      onChange(null, 'La imagen no puede superar los 5 MB.')
      return
    }
    onChange(file)
  }

  function dropFile(event: DragEvent<HTMLLabelElement>) {
    event.preventDefault()
    setDragging(false)
    chooseFile(event.dataTransfer.files[0])
  }

  return (
    <div className="admin-upload-wrap">
      {image && previewUrl ? (
        <div className="admin-image-preview">
          <img src={previewUrl} alt="Vista previa del evento" />
          <div className="admin-image-info">
            <strong>{image.name}</strong>
            <span>{(image.size / 1024 / 1024).toFixed(2)} MB</span>
          </div>
          <label className="admin-upload-change">
            Cambiar imagen
            <input type="file" accept="image/jpeg,image/png,image/webp" onChange={(event) => chooseFile(event.target.files?.[0])} />
          </label>
          <button type="button" className="admin-icon-button" aria-label="Quitar imagen" onClick={() => onChange(null)}>
            <X size={16} aria-hidden="true" />
          </button>
        </div>
      ) : (
        <label
          className={`admin-upload-zone ${dragging ? 'is-dragging' : ''}`}
          onDragOver={(event) => { event.preventDefault(); setDragging(true) }}
          onDragLeave={() => setDragging(false)}
          onDrop={dropFile}
        >
          <input type="file" accept="image/jpeg,image/png,image/webp" onChange={(event) => chooseFile(event.target.files?.[0])} />
          <span className="admin-upload-icon"><ImagePlus size={20} aria-hidden="true" /></span>
          <strong>Arrastra una imagen o <span>explora archivos</span></strong>
          <small>JPG, PNG o WEBP · Máximo 5 MB</small>
        </label>
      )}
    </div>
  )
}

function PublishTrip({ vehicles, onCancel, onPublished }: {
  vehicles: AdminVehicle[]
  onCancel: () => void
  onPublished: () => void
}) {
  const [title, setTitle] = useState('')
  const [artist, setArtist] = useState('')
  const [venue, setVenue] = useState('')
  const [destination, setDestination] = useState('')
  const [price, setPrice] = useState('')
  const [description, setDescription] = useState('')
  const [vehicleId, setVehicleId] = useState('')
  const [capacity, setCapacity] = useState('')
  const [date, setDate] = useState('')
  const [departure, setDeparture] = useState('')
  const [returnTime, setReturnTime] = useState('')
  const [origin, setOrigin] = useState('')
  const [address, setAddress] = useState('')
  const [image, setImage] = useState<File | null>(null)
  const [imageError, setImageError] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const selectedVehicle = vehicles.find((vehicle) => vehicle.id === vehicleId)
  const maxCapacity = selectedVehicle?.capacidad_maxima ?? 0

  function chooseVehicle(id: string) {
    setVehicleId(id)
    const vehicle = vehicles.find((item) => item.id === id)
    if (vehicle) setCapacity(String(vehicle.capacidad_maxima))
    else setCapacity('')
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError(null)
    setSubmitting(true)
    try {
      const departureDate = new Date(`${date}T${departure}`)
      const returnDate = new Date(`${date}T${returnTime}`)
      if (returnDate <= departureDate) returnDate.setDate(returnDate.getDate() + 1)

      const data = new FormData()
      data.set('titulo', title.trim())
      data.set('artista', artist.trim())
      data.set('recinto', venue.trim())
      data.set('descripcion', description.trim())
      data.set('origen', origin.trim())
      data.set('destino', destination)
      data.set('direccion_destino', address.trim())
      data.set('fecha_salida', departureDate.toISOString())
      data.set('fecha_evento', departureDate.toISOString())
      data.set('fecha_retorno', returnDate.toISOString())
      data.set('precio_ida', price)
      data.set('precio_ida_y_vuelta', price)
      data.set('estado', 'programado')
      data.set('patente_vehiculo', selectedVehicle?.patente ?? '')
      data.set('cupos_disponibles', capacity)
      if (image) data.set('imagen_promocional', image)
      await createTrip(data)
      onPublished()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'No se pudo publicar el viaje.')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="admin-publish-page">
      <button className="admin-back-link" onClick={onCancel}><ArrowLeft size={16} aria-hidden="true" /> Volver a viajes</button>
      <div className="admin-page-heading admin-publish-heading">
        <div>
          <p className="admin-eyebrow">Nueva publicación</p>
          <h1>Publicar nuevo viaje</h1>
          <p className="admin-page-subtitle">Completa la información del viaje. Los campos con * son obligatorios.</p>
        </div>
      </div>

      <form className="admin-publish-form" onSubmit={(event) => void submit(event)}>
        <section className="admin-card admin-form-card">
          <div className="admin-form-section-heading">
            <span className="admin-form-step">01</span>
            <div><h2>Información del evento</h2><p>Cuéntales a tus pasajeros sobre el concierto.</p></div>
          </div>
          <div className="admin-form-grid">
            <label className="admin-field-full">
              <span>Título del concierto <b>*</b></span>
              <input required maxLength={100} value={title} onChange={(event) => setTitle(event.target.value)} placeholder="Ej. Gira acústica 2026" />
            </label>
            <label className="admin-field-full">
              <span>Artista <b>*</b></span>
              <input required maxLength={100} value={artist} onChange={(event) => setArtist(event.target.value)} placeholder="Ej. Los Bunkers" />
            </label>
            <label className="admin-field-full">
              <span>Recinto <b>*</b></span>
              <input required maxLength={100} value={venue} onChange={(event) => setVenue(event.target.value)} placeholder="Ej. Estadio Nacional" />
            </label>
            <label>
              <span>Ciudad destino <b>*</b></span>
              <select required value={destination} onChange={(event) => setDestination(event.target.value)}>
                <option value="">Selecciona una ciudad</option>
                {cities.map((city) => <option key={city} value={city}>{city}</option>)}
              </select>
            </label>
            <label>
              <span>Precio por asiento (CLP) <b>*</b></span>
              <input required type="number" min="0" step="1" value={price} onChange={(event) => setPrice(event.target.value)} placeholder="25000" />
            </label>
            <label className="admin-field-full">
              <span>Descripción <small>(opcional)</small></span>
              <textarea rows={3} maxLength={2000} value={description} onChange={(event) => setDescription(event.target.value)} placeholder="Detalles útiles para tus pasajeros…" />
            </label>
            <div className="admin-field-full">
              <span className="admin-field-label">Imagen promocional del evento <small>(opcional)</small></span>
              <UploadArea image={image} onChange={(file, message) => { setImage(file); setImageError(message ?? null) }} />
              {imageError && <p className="admin-inline-error">{imageError}</p>}
            </div>
          </div>
        </section>

        <section className="admin-card admin-form-card">
          <div className="admin-form-section-heading">
            <span className="admin-form-step">02</span>
            <div><h2>Vehículo y cupos</h2><p>Asigna el bus y define cuántos asientos ofrecer.</p></div>
          </div>
          <div className="admin-form-grid">
            <label>
              <span>Vehículo asignado <b>*</b></span>
              <select required value={vehicleId} onChange={(event) => chooseVehicle(event.target.value)}>
                <option value="">Selecciona un vehículo</option>
                {vehicles.map((vehicle) => (
                  <option value={vehicle.id} key={vehicle.id}>
                    {vehicle.patente} · {vehicle.modelo} · {vehicle.capacidad_maxima} asientos
                  </option>
                ))}
              </select>
              {vehicles.length === 0 && <small className="admin-help-text">No hay vehículos registrados para asignar.</small>}
            </label>
            <label>
              <span>Cupos disponibles para el viaje <b>*</b></span>
              <input required type="number" min="1" max={maxCapacity || undefined} value={capacity} onChange={(event) => setCapacity(event.target.value)} disabled={!selectedVehicle} />
              <small className="admin-help-text">Capacidad máxima: {selectedVehicle ? `${maxCapacity} asientos` : 'selecciona un vehículo'}</small>
            </label>
          </div>
        </section>

        <section className="admin-card admin-form-card">
          <div className="admin-form-section-heading">
            <span className="admin-form-step">03</span>
            <div><h2>Logística del viaje</h2><p>Horarios y puntos de salida y llegada.</p></div>
          </div>
          <div className="admin-form-grid">
            <label>
              <span>Fecha del viaje <b>*</b></span>
              <input required type="date" min={new Date().toISOString().slice(0, 10)} value={date} onChange={(event) => setDate(event.target.value)} />
            </label>
            <label>
              <span>Hora de salida <b>*</b></span>
              <input required type="time" value={departure} onChange={(event) => setDeparture(event.target.value)} />
            </label>
            <label>
              <span>Hora de regreso (estimada) <b>*</b></span>
              <input required type="time" value={returnTime} onChange={(event) => setReturnTime(event.target.value)} />
            </label>
            <label>
              <span>Punto de recogida (origen) <b>*</b></span>
              <input required maxLength={100} value={origin} onChange={(event) => setOrigin(event.target.value)} placeholder="Dirección o punto de encuentro" />
            </label>
            <label className="admin-field-full">
              <span>Dirección de destino (llegada) <b>*</b></span>
              <input required maxLength={200} value={address} onChange={(event) => setAddress(event.target.value)} placeholder="Dirección del recinto" />
              <small className="admin-help-text">El destino del viaje se publicará como {destination || 'la ciudad seleccionada'}: {address || 'dirección por definir'}.</small>
            </label>
          </div>
        </section>

        {error && <p className="admin-form-message is-error" role="alert">{error}</p>}
        <div className="admin-form-actions">
          <button type="button" className="admin-button admin-button-outline" onClick={onCancel}>Cancelar</button>
          <button className="admin-button admin-button-green" disabled={submitting || !vehicles.length}>
            {submitting ? <><RefreshCw size={16} className="admin-spin" aria-hidden="true" /> Publicando…</> : <><Plus size={17} aria-hidden="true" /> Publicar viaje</>}
          </button>
        </div>
      </form>
    </div>
  )
}

function Monitor({
  data,
  selectedTripId,
  onSelectTrip,
}: {
  data: AdminData
  selectedTripId: string
  onSelectTrip: (tripId: string) => void
}) {
  const activeTrips = sortUpcoming(data.trips)
  const trip = activeTrips.find((item) => item.id === selectedTripId) ?? activeTrips[0]
  const [selectedSeat, setSelectedSeat] = useState<number | null>(null)
  const seats = useMemo(() => trip ? [...(trip.asientos ?? [])].sort((a, b) => a.num_asiento - b.num_asiento) : [], [trip])
  const seatTotals = trip ? seatState(trip) : { occupied: 0, blocked: 0, available: 0, total: 0 }

  useEffect(() => setSelectedSeat(null), [trip?.id])

  const confirmed = data.reservations.filter(
    (reservation) => reservation.id_viaje === trip?.id && reservation.estado === 'confirmada',
  )
  const passengerById = new Map(data.users.map((user) => [user.id, user]))
  const passengers = confirmed.flatMap((reservation) => {
    const user = reservation.id_pasajero ? passengerById.get(reservation.id_pasajero) : undefined
    return reservation.asientos_reservados.map((seat) => ({
      seat: seat.num_asiento,
      name: user?.nombre_completo ?? 'Pasajero confirmado',
      phone: user?.perfil_pasajero?.telefono ?? 'Teléfono no disponible',
      type: reservation.tipo_viaje === 'ida_vuelta' ? 'Ida y vuelta' : 'Solo ida',
    }))
  }).sort((left, right) => left.seat - right.seat)

  if (!trip) {
    return (
      <>
        <div className="admin-page-heading"><div><p className="admin-eyebrow">Seguimiento</p><h1>Monitor de ocupación</h1></div><span className="admin-live"><i /> Tiempo real</span></div>
        <section className="admin-card admin-empty-state">
          <BusFront size={30} aria-hidden="true" />
          <h2>No hay viajes activos</h2>
          <p>Publica un viaje para monitorear sus asientos y pasajeros.</p>
        </section>
      </>
    )
  }

  function renderSeat(seat: TripSeat) {
    const selected = selectedSeat === seat.num_asiento
    return (
      <button
        type="button"
        className={`admin-seat is-${seat.estado} ${selected ? 'is-selected' : ''}`}
        key={seat.num_asiento}
        title={`Asiento ${seat.num_asiento}: ${seat.estado}`}
        aria-label={`Asiento ${seat.num_asiento}, ${seat.estado}`}
        aria-pressed={selected}
        onClick={() => setSelectedSeat(selected ? null : seat.num_asiento)}
      >
        {seat.num_asiento}
      </button>
    )
  }

  return (
    <>
      <div className="admin-page-heading">
        <div><p className="admin-eyebrow">Seguimiento</p><h1>Monitor de ocupación</h1></div>
        <span className="admin-live"><i /> Tiempo real</span>
      </div>
      <section className="admin-card admin-monitor-trip">
        <div className="admin-monitor-trip-details">
          <span className="admin-monitor-icon"><BusFront size={20} aria-hidden="true" /></span>
          <div>
            <h2>{trip.artista}</h2>
            <div className="admin-trip-meta">
              <span><CalendarDays size={14} aria-hidden="true" /> {formatDate(trip.fecha_salida)}</span>
              <span><Clock3 size={14} aria-hidden="true" /> {formatTime(trip.fecha_salida)}</span>
              <span><MapPin size={14} aria-hidden="true" /> {trip.recinto}</span>
            </div>
          </div>
        </div>
        <label className="admin-monitor-select">
          <span>Cambiar viaje</span>
          <select value={trip.id} onChange={(event) => onSelectTrip(event.target.value)}>
            {activeTrips.map((item) => <option key={item.id} value={item.id}>{item.artista} · {formatDate(item.fecha_salida)}</option>)}
          </select>
        </label>
      </section>
      <section className="admin-monitor-metrics">
        {[
          { title: 'Reservados', count: seatTotals.occupied, color: 'red', icon: Users },
          { title: 'Bloqueados', count: seatTotals.blocked, color: 'amber', icon: Clock3 },
          { title: 'Disponibles', count: seatTotals.available, color: 'green', icon: Check },
        ].map(({ title, count, color, icon: Icon }) => (
          <article className="admin-card admin-monitor-stat" key={title}>
            <span className={`admin-monitor-stat-icon is-${color}`}><Icon size={18} aria-hidden="true" /></span>
            <strong>{count}</strong>
            <span>{title}</span>
          </article>
        ))}
      </section>
      <section className="admin-monitor-grid">
        <article className="admin-card admin-seatmap-card">
          <div className="admin-card-heading">
            <div><p className="admin-eyebrow">Distribución del vehículo</p><h2>Mapa de asientos</h2></div>
            <span className="admin-card-subtitle">{seatTotals.total} asientos</span>
          </div>
          <div className="admin-seat-legend">
            <span><i className="is-green" /> Disponible</span>
            <span><i className="is-red" /> Reservado</span>
            <span><i className="is-amber" /> Bloqueado (5 min)</span>
            <span><i className="is-blue" /> Seleccionado</span>
          </div>
          <div className="admin-bus-layout">
            <div className="admin-bus-front"><span>Frente del bus</span><strong>CONDUCTOR</strong></div>
            <div className="admin-bus-seats">
              {Array.from({ length: Math.ceil(seats.length / 4) }, (_, row) => {
                const rowSeats = seats.slice(row * 4, row * 4 + 4)
                return (
                  <div className="admin-seat-row" key={row}>
                    {rowSeats.slice(0, 2).map(renderSeat)}
                    <span className="admin-seat-aisle" aria-hidden="true">{row + 1}</span>
                    {rowSeats.slice(2, 4).map(renderSeat)}
                  </div>
                )
              })}
            </div>
          </div>
          {selectedSeat !== null && <p className="admin-selected-seat">Asiento {selectedSeat}: {seats.find((seat) => seat.num_asiento === selectedSeat)?.estado}</p>}
        </article>
        <article className="admin-card admin-passengers-card">
          <div className="admin-card-heading">
            <div><p className="admin-eyebrow">Reservas confirmadas</p><h2>Pasajeros del viaje</h2></div>
            <span className="admin-count">{passengers.length}</span>
          </div>
          <div className="admin-passenger-list">
            {passengers.length ? passengers.map((passenger) => (
              <div className="admin-passenger-row" key={`${passenger.seat}-${passenger.name}`}>
                <span className="admin-passenger-seat">{passenger.seat}</span>
                <div className="admin-passenger-copy">
                  <strong>{passenger.name}</strong>
                  <span>{passenger.phone}</span>
                  <small>{passenger.type}</small>
                </div>
                <span className="admin-badge is-green">Confirmado</span>
              </div>
            )) : <div className="admin-empty">Aún no hay pasajeros confirmados.</div>}
          </div>
        </article>
      </section>
    </>
  )
}

export default function AdminPanel() {
  const [view, setView] = useState<AdminView>('dashboard')
  const [selectedTripId, setSelectedTripId] = useState('')
  const [logoutError, setLogoutError] = useState<string | null>(null)
  const sessionUser = useSessionUser()
  const { data, loading, error, refresh } = useTripsData(view)

  useEffect(() => {
    if (!sessionUser || sessionUser.role !== 'administrador') {
      window.location.replace('/admin/login')
    }
  }, [sessionUser?.role])

  useEffect(() => {
    if (data?.trips.length && !data.trips.some((trip) => trip.id === selectedTripId)) {
      setSelectedTripId(data.trips.find((trip) => trip.estado === 'programado')?.id ?? data.trips[0].id)
    }
  }, [data, selectedTripId])

  function goTo(next: AdminView) {
    setView(next)
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  async function logout() {
    setLogoutError(null)
    try {
      await logoutSession()
      window.location.assign('/admin/login')
    } catch (reason) {
      setLogoutError(reason instanceof Error ? reason.message : 'No se pudo cerrar la sesión.')
    }
  }

  if (!sessionUser || sessionUser.role !== 'administrador') return null

  return (
    <div className="admin-shell">
      <header className="admin-topbar">
        <a className="admin-brand" href="/admin/" aria-label="MiTransporte Administración">
          <span className="admin-brand-icon"><BusFront size={19} aria-hidden="true" /></span>
          <span><strong>MiTransporte</strong><small>Administración</small></span>
        </a>
        <nav className="admin-navigation" aria-label="Navegación de administración">
          <button className={view === 'dashboard' ? 'is-active' : ''} onClick={() => goTo('dashboard')}><LayoutDashboard size={15} aria-hidden="true" /> Dashboard</button>
          <button className={view === 'trips' ? 'is-active' : ''} onClick={() => goTo('trips')}><BusFront size={15} aria-hidden="true" /> Viajes</button>
          <button className={`admin-nav-publish ${view === 'publish' ? 'is-active' : ''}`} onClick={() => goTo('publish')}><Plus size={15} aria-hidden="true" /> Publicar</button>
          <button className={view === 'monitor' ? 'is-active' : ''} onClick={() => goTo('monitor')}><Activity size={15} aria-hidden="true" /> Monitor</button>
          <button className={view === 'notifications' ? 'is-active' : ''} onClick={() => goTo('notifications')}><Bell size={15} aria-hidden="true" /> Avisos</button>
        </nav>
        <button className="admin-exit-button" onClick={() => void logout()}><ArrowLeft size={15} aria-hidden="true" /> Salir</button>
      </header>

      <main className="admin-main">
        {logoutError && <p className="admin-form-message is-error" role="alert">{logoutError}</p>}
        {error && <div className="admin-alert" role="alert"><span>{error}</span><button onClick={() => void refresh(true)}>Reintentar</button></div>}
        {loading && !data ? (
          <div className="admin-loading"><RefreshCw size={20} className="admin-spin" aria-hidden="true" /> Cargando datos del panel…</div>
        ) : data ? (
          <>
            {view === 'dashboard' && <Dashboard data={data} onPublish={() => goTo('publish')} onTrips={() => goTo('trips')} onMonitor={(id) => { setSelectedTripId(id); goTo('monitor') }} onRefresh={() => void refresh()} />}
            {view === 'trips' && <TripsView data={data} onMonitor={(id) => { setSelectedTripId(id); goTo('monitor') }} onPublish={() => goTo('publish')} onRefresh={() => refresh()} />}
            {view === 'publish' && <PublishTrip vehicles={data.vehicles} onCancel={() => goTo('trips')} onPublished={() => { void refresh(); goTo('trips') }} />}
            {view === 'monitor' && <Monitor data={data} selectedTripId={selectedTripId} onSelectTrip={setSelectedTripId} />}
            {view === 'notifications' && (
              <AdminNotifications trips={data.trips} users={data.users} />
            )}
          </>
        ) : null}
      </main>
      <footer className="admin-footer"><span>MiTransporte · Administración</span><span>Datos conectados a la API</span></footer>
    </div>
  )
}
