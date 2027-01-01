import React, { useEffect } from 'react'
import { BrowserRouter, Routes, Route, Navigate, useLocation, useNavigate } from 'react-router-dom'
import { Toaster } from 'react-hot-toast'
import { useAuthStore } from './store/authStore'
import LoginPage from './pages/LoginPage'
import RegisterPage from './pages/RegisterPage'
import LibraryPage from './pages/LibraryPage'
import BookPage from './pages/BookPage'
import UploadPage from './pages/UploadPage'
import AuthorsPage from './pages/AuthorsPage'
import SettingsPage from './pages/SettingsPage'
import FriendsPage from './pages/FriendsPage'
import Layout from './components/Layout'
import { analysisAPI } from './utils/api'

// Los enlaces de los correos (verificar cuenta, recuperar contraseña) llegan a «/?action=…&token=…»: se llevan a /login conservando los datos
function ActionRedirect() {
  const { pathname, search } = useLocation()
  const navigate = useNavigate()
  useEffect(() => {
    if (pathname === '/' && /[?&]action=(verify|reset)\b/.test(search)) navigate('/login' + search, { replace: true })
  }, [pathname, search, navigate])
  return null
}

function PrivateRoute({ children }) {
  const token = useAuthStore(s => s.token)
  return token ? children : <Navigate to="/login" replace />
}

export default function App() {
  const init = useAuthStore(s => s.init)
  const token = useAuthStore(s => s.token)
  
  useEffect(() => { init() }, [init])

  // Disparar reparación de eventos clave una sola vez tras la actualización
  useEffect(() => {
    if (token && !localStorage.getItem('repair_v3')) {
      const triggerRepair = async () => {
        try {
          analysisAPI.repairAllEvents()
          localStorage.setItem('repair_v3', 'true')
        } catch (e) {
          console.error('Error:', e)
        }
      }
      triggerRepair()
    }
  }, [token])

  // Busca el año de publicación de los libros que aún no lo tienen (como mucho una vez al día por navegador)
  useEffect(() => {
    if (!token) return
    try {
      const hoy = new Date().toISOString().slice(0, 10)
      if (localStorage.getItem('years_day_v3') === hoy) return
      localStorage.setItem('years_day_v3', hoy)
      analysisAPI.fillYears().catch(() => {})
    } catch {}
  }, [token])

  return (
    <BrowserRouter>
      <Toaster
        position="top-right"
        toastOptions={{
          style: {
            fontFamily: 'var(--font-body)',
            background: 'var(--ink)',
            color: 'var(--paper)',
            borderRadius: '4px',
          },
        }}
      />
      <ActionRedirect />
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />
        <Route path="/" element={<PrivateRoute><Layout /></PrivateRoute>}>
          <Route index element={<LibraryPage />} />
          <Route path="upload" element={<UploadPage />} />
          <Route path="authors" element={<AuthorsPage />} />
          <Route path="friends" element={<FriendsPage />} />
          <Route path="settings" element={<SettingsPage />} />
          {/* Rutas antiguas: ahora todo está en Ajustes */}
          <Route path="profile" element={<Navigate to="/settings" replace />} />
          <Route path="profile/api" element={<Navigate to="/settings?tab=ia" replace />} />
          <Route path="book/:id" element={<BookPage />} />
        </Route>
      </Routes>
    </BrowserRouter>
  )
}
