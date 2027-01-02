import React, { useEffect, useState } from 'react'
import toast from 'react-hot-toast'
import { api } from '../utils/api'

// Mi Perfil: qué eventos avisan y por qué canal (campana de la app y/o webhook genérico)
export default function NotificationsCard() {
  const [prefs, setPrefs] = useState(null)

  useEffect(() => {
    api.get('/users/notifications/prefs').then(({ data }) => setPrefs(data)).catch(() => toast.error('No se pudieron cargar los avisos'))
  }, [])

  if (!prefs) return <p style={{ color: 'var(--mist)', fontSize: '0.9rem' }}>Cargando...</p>

  const cambiar = (evento, canal, valor) =>
    setPrefs(p => ({ ...p, eventos: { ...p.eventos, [evento]: { ...p.eventos[evento], [canal]: valor } } }))

  const guardar = async () => {
    try {
      const { data } = await api.put('/users/notifications/prefs', { eventos: prefs.eventos, webhook_url: prefs.webhook_url })
      setPrefs(data)
      toast.success('Avisos guardados')
    } catch (e) {
      toast.error(e.response?.data?.detail || 'No se pudo guardar')
    }
  }

  const probar = async () => {
    try {
      await api.post('/users/notifications/test')
      toast.success('Aviso de prueba enviado: mira la campana')
    } catch { toast.error('No se pudo enviar la prueba') }
  }

  return (
    <div style={{ display: 'grid', gap: '1rem' }}>
      <p style={{ color: 'var(--mist)', fontSize: '0.9rem', margin: 0 }}>
        Elige de qué quieres que te avise BookTracker: en la campana de la app y, si lo configuras, en un webhook propio (recibe un POST con JSON:
        app, evento, titulo, mensaje, book_id).
      </p>
      <table style={{ width: '100%', fontSize: '0.9rem', borderCollapse: 'collapse' }}>
        <thead><tr style={{ textAlign: 'left' }}><th>Evento</th><th>Campana</th><th>Webhook</th></tr></thead>
        <tbody>
          {Object.entries(prefs.catalogo).map(([ev, etiqueta]) => (
            <tr key={ev}>
              <td style={{ padding: '0.35rem 0' }}>{etiqueta}</td>
              <td><input type="checkbox" checked={prefs.eventos[ev].app} onChange={e => cambiar(ev, 'app', e.target.checked)} /></td>
              <td><input type="checkbox" checked={prefs.eventos[ev].webhook} onChange={e => cambiar(ev, 'webhook', e.target.checked)} /></td>
            </tr>
          ))}
        </tbody>
      </table>
      <label style={{ display: 'grid', gap: '0.3rem', fontSize: '0.85rem' }}>
        URL del webhook (opcional, https público)
        <input type="url" placeholder="https://…" value={prefs.webhook_url || ''} onChange={e => setPrefs(p => ({ ...p, webhook_url: e.target.value }))}
          style={{ padding: '0.5rem', borderRadius: 8, border: '1px solid var(--paper-dark)' }} />
      </label>
      <button className="premium-btn primary" style={{ justifyContent: 'center' }} onClick={guardar}>Guardar avisos</button>
      <button className="premium-btn secondary" style={{ justifyContent: 'center' }} onClick={probar}>Enviar aviso de prueba</button>
    </div>
  )
}
