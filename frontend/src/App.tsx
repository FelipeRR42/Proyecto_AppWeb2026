import { useCallback, useEffect, useRef, useState } from 'react'
import { BusFront } from 'lucide-react'
import HeroSection from './components/HeroSection'
import HomeTripsSection from './components/HomeTripsSection'
import HowItWorks from './components/HowItWorks'
import LoginPage from './components/LoginPage'
import PassengerNotificationsPage from './components/PassengerNotificationsPage'
import PassengerProfilePage from './components/PassengerProfilePage'
import RegisterPage from './components/RegisterPage'
import ReservationView from './components/ReservationView'
import SiteHeader from './components/SiteHeader'
import TripsSection from './components/TripsSection'
import { getTripById } from './services/trips'
import type { Trip } from './types/trip'
import AdminPanel from './components/AdminPanel'
import AdminLoginPage from './components/AdminLoginPage'
import { AdminRoute } from './components/AuthGuards'

function tripIdFromPath(pathname: string): string | null {
  const match = pathname.match(/^\/viajes\/([^/]+)\/asientos\/?$/)
  if (!match) return null

  try {
    return decodeURIComponent(match[1])
  } catch {
    return null
  }
}

export default function App() {
  const [reloadKey, setReloadKey] = useState(0)
  const [selectedTripId, setSelectedTripId] = useState<string | null>(() =>
    tripIdFromPath(window.location.pathname),
  )
  const [selectedTrip, setSelectedTrip] = useState<Trip | null>(null)
  const [selectedTripLoading, setSelectedTripLoading] = useState(false)
  const [selectedTripError, setSelectedTripError] = useState<string | null>(null)
  const [selectedTripReloadKey, setSelectedTripReloadKey] = useState(0)
  const [returnedToReservation, setReturnedToReservation] = useState(false)
  const lastPathname = useRef(window.location.pathname)

  const retryTrips = useCallback(() => setReloadKey((key) => key + 1), [])
  const retrySelectedTrip = useCallback(() => {
    setSelectedTripReloadKey((key) => key + 1)
    retryTrips()
  }, [retryTrips])
  const openTripReservation = useCallback((tripId: string) => {
    const path = `/viajes/${encodeURIComponent(tripId)}/asientos`
    window.history.pushState({ reservationTripId: tripId }, '', path)
    lastPathname.current = path
    setReturnedToReservation(false)
    setSelectedTrip(null)
    setSelectedTripLoading(true)
    setSelectedTripId(tripId)
  }, [])

  const backFromReservation = useCallback(() => {
    const state = window.history.state
    if (
      typeof state === 'object' &&
      state !== null &&
      state.reservationTripId === selectedTripId
    ) {
      window.history.back()
      return
    }

    window.location.assign('/viajes')
  }, [selectedTripId])

  useEffect(() => {
    function syncRoute() {
      const previousTripId = tripIdFromPath(lastPathname.current)
      const nextPathname = window.location.pathname
      const nextTripId = tripIdFromPath(nextPathname)

      if (previousTripId && previousTripId !== nextTripId) {
        const hasSelection =
          sessionStorage.getItem(`seat-selection-active:${previousTripId}`) === '1'
        const hasReservation =
          sessionStorage.getItem(`active-reservation:${previousTripId}`) !== null
        if (hasSelection || hasReservation) {
          sessionStorage.setItem(`seat-selection-left:${previousTripId}`, '1')
        }
        sessionStorage.removeItem(`seat-selection-active:${previousTripId}`)
      }

      setReturnedToReservation(
        Boolean(
          nextTripId &&
          previousTripId !== nextTripId &&
          sessionStorage.getItem(`seat-selection-left:${nextTripId}`) === '1',
        ),
      )
      setSelectedTripId(nextTripId)
      setSelectedTripReloadKey((key) => key + 1)
      lastPathname.current = nextPathname
    }

    window.addEventListener('popstate', syncRoute)
    return () => window.removeEventListener('popstate', syncRoute)
  }, [])

  useEffect(() => {
    if (!selectedTripId) {
      setSelectedTrip(null)
      setSelectedTripError(null)
      return
    }

    const tripId = selectedTripId
    const controller = new AbortController()

    async function loadSelectedTrip() {
      setSelectedTripLoading(true)
      setSelectedTripError(null)

      try {
        setSelectedTrip(await getTripById(tripId, controller.signal))
      } catch (reason) {
        if (controller.signal.aborted) return
        setSelectedTripError(
          reason instanceof Error
            ? reason.message
            : 'Ocurrió un error inesperado al consultar la API.',
        )
      } finally {
        if (!controller.signal.aborted) setSelectedTripLoading(false)
      }
    }

    void loadSelectedTrip()
    return () => controller.abort()
  }, [selectedTripId, selectedTripReloadKey])

  const pathname = window.location.pathname.replace(/\/+$/, '') || '/'
  if (pathname === '/login' || pathname === '/ingresar') return <LoginPage />
  if (pathname === '/registro') return <RegisterPage />
  if (pathname === '/admin/login') return <AdminLoginPage />
  if (pathname === '/admin' || pathname.startsWith('/admin/')) {
    return (
      <AdminRoute>
        <AdminPanel />
      </AdminRoute>
    )
  }
  if (pathname === '/perfil') return <PassengerProfilePage />
  if (pathname === '/notificaciones') return <PassengerNotificationsPage />

  return (
    <>
      <SiteHeader />
      <main>
        {selectedTripId ? (
          <ReservationView
            key={selectedTripId}
            trip={selectedTrip}
            loading={selectedTripLoading}
            error={selectedTripError}
            onBack={backFromReservation}
            onRetry={retrySelectedTrip}
            recoveryKey={selectedTripReloadKey}
            returnedFromHistory={returnedToReservation}
          />
        ) : pathname === '/viajes' ? (
          <section className="search-page">
            <p className="section-kicker">Encuentra tu próximo viaje</p>
            <h1 className="page-title">Buscar viajes</h1>
            <TripsSection
              onChooseSeat={openTripReservation}
              reloadKey={reloadKey}
            />
          </section>
        ) : (
          <>
            <HeroSection />
            <section className="feature-strip" aria-label="Ventajas de MiTransporte">
              <div className="feature-item">
                <span className="feature-icon">01</span>
                <span><strong>Viajes a conciertos</strong> en un solo lugar</span>
              </div>
              <div className="feature-item">
                <span className="feature-icon">02</span>
                <span><strong>Tu asiento asegurado</strong> para disfrutar tranquilo</span>
              </div>
              <div className="feature-item">
                <span className="feature-icon">03</span>
                <span><strong>Ida y vuelta</strong> para volver sin preocupaciones</span>
              </div>
            </section>
            <HomeTripsSection
              onChooseSeat={openTripReservation}
              reloadKey={reloadKey}
            />
            <HowItWorks />
          </>
        )}
      </main>
      <footer className="site-footer">
        <a className="brand footer-brand" href="/">
          <span className="brand-icon"><BusFront size={15} aria-hidden="true" /></span>
          <span>MiTransporte</span>
        </a>
        <p>Tu viaje al concierto, sin complicaciones.</p>
        <a className="footer-admin-link" href="/admin/login">Acceso Administración</a>
      </footer>
    </>
  )
}
