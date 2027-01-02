import React, { useEffect, useState, useCallback } from 'react'
import { Bell } from 'lucide-react'
import { api } from '../utils/api'
import './NotificationBell.css'

const ICONOS = { libro_completo: '✅', libro_error: '⚠️', cola_vacia: '📭', prueba: '🔔' }

// Campana de avisos propios de la app (sin bot ni servicios externos); cada usuario elige los eventos en Mi Perfil
export default function NotificationBell({ variant = 'nav' }) {
  const [data, setData] = useState({ no_leidas: 0, avisos: [] })
  const [abierto, setAbierto] = useState(false)
  const [usaCampana, setUsaCampana] = useState(true)   // se oculta si ningún evento avisa en la campana (p. ej. con Telegram)

  const cargar = useCallback(async () => {
    try {
      const { data } = await api.get('/users/notifications')
      setData(data)
    } catch { /* sin conexión: se reintenta en el siguiente ciclo */ }
  }, [])

  const cargarPrefs = useCallback(async () => {
    try {
      const { data } = await api.get('/users/notifications/prefs')
      setUsaCampana(Object.values(data.eventos || {}).some(e => e.app))
    } catch { /* se deja visible */ }
  }, [])

  useEffect(() => {
    cargarPrefs()
    window.addEventListener('avisos-prefs', cargarPrefs)
    return () => window.removeEventListener('avisos-prefs', cargarPrefs)
  }, [cargarPrefs])

  useEffect(() => {
    cargar()
    const t = setInterval(cargar, 45000)
    return () => clearInterval(t)
  }, [cargar])

  const alternar = async () => {
    const nuevo = !abierto
    setAbierto(nuevo)
    if (nuevo && data.no_leidas > 0) {
      try { await api.post('/users/notifications/read'); setData(d => ({ ...d, no_leidas: 0 })) } catch { /* se marcará la próxima vez */ }
    }
  }

  if (!usaCampana) return null

  return (
    <div className={`notif-bell notif-${variant}`}>
      <button className={variant === 'nav' ? 'nav-item notif-btn' : 'notif-btn-mobile'} onClick={alternar} aria-label="Avisos">
        <span className="notif-icon">
          <Bell size={variant === 'nav' ? 18 : 17} strokeWidth={1.5} />
          {data.no_leidas > 0 && <span className="notif-count">{data.no_leidas}</span>}
        </span>
        {variant === 'nav' && <span>Avisos</span>}
      </button>
      {abierto && (
        <>
          <div className="notif-backdrop" onClick={() => setAbierto(false)} />
          <div className="notif-panel" role="dialog" aria-label="Avisos">
            <div className="notif-panel-title">Avisos</div>
            {data.avisos.length === 0 ? (
              <p className="notif-empty">Sin avisos. Elige cuáles quieres recibir en Ajustes → Mi perfil.</p>
            ) : data.avisos.map(a => (
              <div key={a.id} className={`notif-item ${a.leida ? '' : 'nueva'}`}>
                <span>{ICONOS[a.evento] || '🔔'}</span>
                <div>
                  <strong>{a.titulo}</strong>
                  {a.cuerpo && <div className="notif-body">{a.cuerpo}</div>}
                  <div className="notif-date">{a.fecha ? new Date(a.fecha + (a.fecha.endsWith('Z') ? '' : 'Z')).toLocaleString('es-ES', { dateStyle: 'short', timeStyle: 'short' }) : ''}</div>
                </div>
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  )
}
