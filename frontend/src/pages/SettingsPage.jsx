import React from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { ArrowLeft, LogOut, ShieldCheck, Cpu, Activity } from 'lucide-react'
import { useAuthStore } from '../store/authStore'
import ProfilePage from './ProfilePage'
import APISettingsPage from './APISettingsPage'
import JobsPanel from './JobsPanel'
import './SettingsPage.css'

// Una sola entrada para todo: cuenta y seguridad (contraseña, 2FA, Face ID, atajo) e inteligencia artificial
const TABS = [
  { id: 'cuenta', label: 'Cuenta y seguridad', icon: ShieldCheck },
  { id: 'ia', label: 'Inteligencia artificial', icon: Cpu },
  { id: 'trabajos', label: 'Trabajos', icon: Activity },
]

export default function SettingsPage() {
  const user = useAuthStore(s => s.user)
  const logout = useAuthStore(s => s.logout)
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const tab = ['ia', 'trabajos'].includes(params.get('tab')) ? params.get('tab') : 'cuenta'

  const handleLogout = () => { logout(); navigate('/login') }

  return (
    <div className="premium-page settings-page">
      <div className="premium-header">
        <button className="back-link" onClick={() => navigate('/')}>
          <ArrowLeft size={16} /> Volver a Biblioteca
        </button>
        <h1>Ajustes</h1>
      </div>

      <div className="premium-card settings-user">
        <div className="user-avatar settings-avatar" style={{ background: user?.avatar_color || '#6366f1' }}>
          {user?.username?.[0]?.toUpperCase() || '?'}
        </div>
        <div className="settings-user-info">
          <strong>{user?.username}</strong>
          <span>{user?.email}</span>
        </div>
        <button className="premium-btn secondary settings-logout" onClick={handleLogout}>
          <LogOut size={16} /> Cerrar sesión
        </button>
      </div>

      {/* Móvil: desplegable (las tres pestañas no caben en una fila) */}
      <div className="settings-select-wrap">
        <select className="settings-select" value={tab} aria-label="Apartado de Ajustes"
                onChange={e => setParams(e.target.value === 'cuenta' ? {} : { tab: e.target.value }, { replace: true })}>
          {TABS.map(t => <option key={t.id} value={t.id}>{t.label}</option>)}
        </select>
      </div>

      <div className="settings-tabs" role="tablist">
        {TABS.map(t => (
          <button key={t.id} role="tab" aria-selected={tab === t.id}
                  className={`settings-tab ${tab === t.id ? 'active' : ''}`}
                  onClick={() => setParams(t.id === 'cuenta' ? {} : { tab: t.id }, { replace: true })}>
            <t.icon size={16} strokeWidth={1.6} /> {t.label}
          </button>
        ))}
      </div>

      <div className="settings-body">
        {tab === 'ia' ? <APISettingsPage embedded /> : tab === 'trabajos' ? <JobsPanel /> : <ProfilePage embedded />}
      </div>
    </div>
  )
}
