import React, { useEffect, useState } from 'react'
import toast from 'react-hot-toast'
import { api } from '../utils/api'

// Mi Perfil: qué eventos avisan y por qué canal (campana de la app y/o webhook genérico)
export default function NotificationsCard() {
  const [prefs, setPrefs] = useState(null)
  const [token, setToken] = useState('')   // solo lo escrito ahora: el guardado nunca vuelve del servidor

  useEffect(() => {
    api.get('/users/notifications/prefs').then(({ data }) => setPrefs(data)).catch(() => toast.error('No se pudieron cargar los avisos'))
  }, [])

  if (!prefs) return <p style={{ color: 'var(--mist)', fontSize: '0.9rem' }}>Cargando...</p>

  const cambiar = (evento, canal, valor) =>
    setPrefs(p => ({ ...p, eventos: { ...p.eventos, [evento]: { ...p.eventos[evento], [canal]: valor } } }))

  const guardar = async () => {
    try {
      const body = { eventos: prefs.eventos, webhook_url: prefs.webhook_url, telegram_chat_id: prefs.telegram_chat_id || '' }
      if (token.trim()) body.telegram_token = token.trim()
      const { data } = await api.put('/users/notifications/prefs', body)
      setToken('')
      setPrefs(data)
      window.dispatchEvent(new Event('avisos-prefs'))   // la campana se muestra u oculta al momento
      toast.success('Avisos guardados')
    } catch (e) {
      toast.error(e.response?.data?.detail || 'No se pudo guardar')
    }
  }

  const quitarToken = async () => {
    if (!window.confirm('Se borrará el token del bot guardado. ¿Continuar?')) return
    try {
      const { data } = await api.put('/users/notifications/prefs', { eventos: prefs.eventos, webhook_url: prefs.webhook_url, telegram_chat_id: prefs.telegram_chat_id || '', telegram_token: '' })
      setPrefs(data)
      toast.success('Token borrado')
    } catch { toast.error('No se pudo borrar') }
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
        Elige de qué quieres que te avise BookTracker: en la campana de la app, en tu bot de Telegram y/o en un webhook propio (recibe un POST con JSON:
        app, evento, titulo, mensaje, book_id).
      </p>
      <table style={{ width: '100%', fontSize: '0.9rem', borderCollapse: 'collapse' }}>
        <thead><tr style={{ textAlign: 'left' }}><th>Evento</th><th>Campana</th><th>Telegram</th><th>Webhook</th></tr></thead>
        <tbody>
          {Object.entries(prefs.catalogo).map(([ev, etiqueta]) => (
            <tr key={ev}>
              <td style={{ padding: '0.35rem 0' }}>{etiqueta}</td>
              <td><input type="checkbox" checked={prefs.eventos[ev].app} onChange={e => cambiar(ev, 'app', e.target.checked)} /></td>
              <td><input type="checkbox" checked={prefs.eventos[ev].telegram} onChange={e => cambiar(ev, 'telegram', e.target.checked)} /></td>
              <td><input type="checkbox" checked={prefs.eventos[ev].webhook} onChange={e => cambiar(ev, 'webhook', e.target.checked)} /></td>
            </tr>
          ))}
        </tbody>
      </table>
      <button className="premium-btn secondary" style={{ justifyContent: 'center' }}
        onClick={() => setPrefs(p => ({ ...p, eventos: Object.fromEntries(Object.entries(p.eventos).map(([k, v]) => [k, { ...v, app: false }])) }))}>
        Quitar la campana (usar solo Telegram/webhook)
      </button>
      <div style={{ display: 'grid', gap: '0.6rem', padding: '0.8rem', border: '1px solid var(--paper-dark)', borderRadius: 8 }}>
        <strong style={{ fontSize: '0.9rem' }}>Telegram (tu propio bot)</strong>
        <details style={{ fontSize: '0.85rem', color: 'var(--mist)' }}>
          <summary style={{ cursor: 'pointer' }}>Cómo conseguir el token y el chat_id</summary>
          <ol style={{ paddingLeft: '1.2rem', margin: '0.5rem 0', display: 'grid', gap: '0.3rem' }}>
            <li>En Telegram busca <strong>@BotFather</strong> (el oficial, con check azul) y pulsa <em>Iniciar</em>.</li>
            <li>Envíale <code>/newbot</code>. Te pide un <strong>nombre</strong> (p. ej. «BookTracker de Ana») y un <strong>usuario</strong> único que termine en <code>bot</code> (p. ej. <code>booktracker_ana_bot</code>).</li>
            <li>BotFather te responde con el <strong>token</strong> (<code>123456789:AAH…</code>). Es como una contraseña: no lo compartas. Si se filtra, usa <code>/revoke</code> en BotFather.</li>
            <li>Abre tu bot (enlace <code>t.me/tu_usuario_bot</code>) y pulsa <em>Iniciar</em> o escríbele algo: un bot no puede escribirte primero.</li>
            <li>Para el <strong>chat_id</strong>: escribe a <strong>@userinfobot</strong> y te dice tu «Id» (un número). O abre en tu navegador <code>https://api.telegram.org/bot&lt;TOKEN&gt;/getUpdates</code> y busca <code>"chat":{'{'}"id":…</code>.</li>
            <li>Pega aquí el token y el chat_id, marca los eventos en la columna Telegram, guarda y pulsa «Enviar aviso de prueba».</li>
          </ol>
        </details>
        <input type="password" autoComplete="off" placeholder={prefs.telegram_token_guardado ? 'Token guardado (escribe otro para cambiarlo)' : 'Token del bot (123456789:AAH…)'}
          value={token} onChange={e => setToken(e.target.value)} style={{ padding: '0.5rem', borderRadius: 8, border: '1px solid var(--paper-dark)' }} />
        <input type="text" inputMode="numeric" placeholder="Tu chat_id (número)" value={prefs.telegram_chat_id || ''}
          onChange={e => setPrefs(p => ({ ...p, telegram_chat_id: e.target.value }))} style={{ padding: '0.5rem', borderRadius: 8, border: '1px solid var(--paper-dark)' }} />
        {prefs.telegram_token_guardado && (
          <button className="premium-btn secondary" style={{ justifyContent: 'center' }} onClick={quitarToken}>Borrar el token guardado</button>
        )}
      </div>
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
