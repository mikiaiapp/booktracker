import React, { useState, useEffect, useRef, useCallback } from 'react'
import { useNavigate } from 'react-router-dom'
import toast from 'react-hot-toast'
import { ArrowLeft, Cpu, Key, Zap, CheckCircle2, XCircle, Loader2, CloudCheck, CloudUpload, Volume2 } from 'lucide-react'
import { api } from '../utils/api'
import './APISettingsPage.css'

const MODELS = [
  { id: 'gemini-2.5-flash', name: 'Gemini 2.5 Flash', desc: 'Rápido y gratuito. Ideal para resumen de capítulos.', badge: 'Gratis', badgeColor: '#10b981' },
  { id: 'gemini-2.5-pro', name: 'Gemini 2.5 Pro', desc: 'Máxima capacidad. Recomendado para Ensayos y Personajes.', badge: 'Gratis', badgeColor: '#10b981' },
  { id: 'llama-3.3-70b-versatile', name: 'Llama 3.3 70B', desc: 'Open‑source potente vía Groq Cloud.', badge: 'Gratis', badgeColor: '#10b981' },
  { id: 'gpt-4o-mini', name: 'GPT-4o Mini', desc: 'Económico y preciso (OpenAI).', badge: 'Pago', badgeColor: '#f59e0b' },
  { id: 'gpt-4o', name: 'GPT-4o', desc: 'Máxima potencia disponible (OpenAI).', badge: 'Pago', badgeColor: '#ef4444' },
]

// Tarjetas de los modelos que el proveedor ofrece de verdad (la lista sale de las claves guardadas)
const PROVIDER_CARD = {
  gemini: { label: 'Google Gemini', badge: 'Gratis', badgeColor: '#10b981' },
  groq: { label: 'Groq Cloud', badge: 'Gratis', badgeColor: '#10b981' },
  openai: { label: 'OpenAI', badge: 'Pago', badgeColor: '#f59e0b' },
}
const fmtCtx = (n) => (n >= 1e6 ? `${Math.round(n / 1e5) / 10} M` : `${Math.round(n / 1000)} k`) + ' tokens'

const OPENAI_VOICES = [
  { id: 'alloy', name: 'Alloy', desc: 'Equilibrada y neutra' },
  { id: 'echo', name: 'Echo', desc: 'Masculina, cálida y clara' },
  { id: 'fable', name: 'Fable', desc: 'Dramática, acento británico' },
  { id: 'onyx', name: 'Onyx', desc: 'Masculina, profunda y autoritaria' },
  { id: 'nova', name: 'Nova', desc: 'Femenina, enérgica y profesional' },
  { id: 'shimmer', name: 'Shimmer', desc: 'Femenina, dulce y profesional' },
]
// Voces de Gemini: gratis con tu clave de Gemini (con los límites diarios de Google)
const GEMINI_VOICES = [
  { id: 'Kore', name: 'Kore', desc: 'Femenina · firme y clara' },
  { id: 'Zephyr', name: 'Zephyr', desc: 'Femenina · brillante' },
  { id: 'Leda', name: 'Leda', desc: 'Femenina · juvenil' },
  { id: 'Aoede', name: 'Aoede', desc: 'Femenina · ligera y fresca' },
  { id: 'Callirrhoe', name: 'Callirrhoe', desc: 'Femenina · tranquila' },
  { id: 'Despina', name: 'Despina', desc: 'Femenina · suave' },
  { id: 'Erinome', name: 'Erinome', desc: 'Femenina · clara y precisa' },
  { id: 'Sulafat', name: 'Sulafat', desc: 'Femenina · cálida' },
  { id: 'Gacrux', name: 'Gacrux', desc: 'Femenina · madura' },
  { id: 'Puck', name: 'Puck', desc: 'Masculina · animada' },
  { id: 'Charon', name: 'Charon', desc: 'Masculina · informativa' },
  { id: 'Fenrir', name: 'Fenrir', desc: 'Masculina · entusiasta' },
  { id: 'Orus', name: 'Orus', desc: 'Masculina · firme' },
  { id: 'Algieba', name: 'Algieba', desc: 'Masculina · suave' },
  { id: 'Achird', name: 'Achird', desc: 'Masculina · amistosa' },
  { id: 'Sadaltager', name: 'Sadaltager', desc: 'Masculina · experta' },
]
// Voces de Microsoft: gratis, sin clave y sin cuota (también son la reserva si Gemini u OpenAI se quedan sin cuota)
const EDGE_VOICES = [
  { id: 'es-ES-ElviraNeural', name: 'Elvira', desc: 'Femenina · clara y natural' },
  { id: 'es-ES-XimenaNeural', name: 'Ximena', desc: 'Femenina · cálida' },
  { id: 'es-ES-AlvaroNeural', name: 'Álvaro', desc: 'Masculina · grave y pausada' },
]
const VOICES = [...EDGE_VOICES, ...GEMINI_VOICES, ...OPENAI_VOICES]

const PROVIDERS = [
  {
    key: 'gemini',
    label: 'Google Gemini',
    field: 'gemini_api_key',
    placeholder: 'AIza...',
    link: 'https://aistudio.google.com/app/apikey',
    linkLabel: 'Obtener clave gratis ↗',
    badge: 'Gratis',
    badgeColor: '#10b981',
    description: 'Modelos Gemini Flash y Pro.',
    models: ['gemini-2.5-flash', 'gemini-2.5-pro'],
  },
  {
    key: 'groq',
    label: 'Groq Cloud',
    field: 'groq_api_key',
    placeholder: 'gsk_...',
    link: 'https://console.groq.com/keys',
    linkLabel: 'Obtener clave gratis ↗',
    badge: 'Gratis',
    badgeColor: '#10b981',
    description: 'Llama 3.3 70B y otros modelos abiertos.',
    models: ['llama-3.3-70b-versatile'],
  },
  {
    key: 'openai',
    label: 'OpenAI',
    field: 'openai_api_key',
    placeholder: 'sk-proj-...',
    link: 'https://platform.openai.com/api-keys',
    linkLabel: 'Gestionar claves ↗',
    badge: 'Pago',
    badgeColor: '#ef4444',
    description: 'GPT-4o Mini y GPT-4o.',
    models: ['gpt-4o-mini', 'gpt-4o'],
  },
]

export default function APISettingsPage({ embedded = false }) {
  const navigate = useNavigate()
  const [loading, setLoading] = useState(true)
  const [syncing, setSyncing] = useState(false)
  const [testing, setTesting] = useState({})
  const [resumming, setResumming] = useState(false)
  const [available, setAvailable] = useState([])
  const [settings, setSettings] = useState({
    gemini_api_key: '',
    openai_api_key: '',
    groq_api_key: '',
    preferred_model: 'gemini-2.5-flash',
    tts_voice: 'alloy',
    tts_speed: '1.0',
    has_gemini: false,
    has_openai: false,
    has_groq: false,
  })

  // Para evitar guardar la carga inicial
  const lastSavedSettings = useRef(null)
  const debounceTimer = useRef(null)
  const sampleAudioRef = useRef(null)
  const audioCacheRef = useRef({})

  // Al salir de la pantalla se para la muestra que suene
  useEffect(() => () => {
    try { sampleAudioRef.current?.pause() } catch (e) {}
  }, [])

  const playVoiceSample = useCallback(async (voiceId, speedVal) => {
    try { sampleAudioRef.current?.pause() } catch (e) {}

    let audio = audioCacheRef.current[voiceId]
    if (!audio) {
      const token = localStorage.getItem('bt_token')
      const tId = toast.loading('Generando muestra de la voz…')
      try {
        const r = await fetch(`/api/analysis/tts/sample?voice=${voiceId}&token=${encodeURIComponent(token)}`)
        if (!r.ok) {
          const j = await r.json().catch(() => ({}))
          toast.error(j.detail || 'No se pudo generar la muestra de esta voz', { id: tId })
          return
        }
        const blob = await r.blob()
        toast.dismiss(tId)
        audio = new Audio(URL.createObjectURL(blob))
        audioCacheRef.current[voiceId] = audio
      } catch (e) {
        toast.error('No se pudo generar la muestra de esta voz', { id: tId })
        return
      }
    }

    audio.playbackRate = parseFloat(speedVal || '1.0') || 1.0
    audio.currentTime = 0
    audio.play().catch(e => console.warn('Muestra de audio bloqueada por autoplay:', e))
    sampleAudioRef.current = audio
  }, [])

  const handleVoiceChange = (voiceId) => {
    setSettings(prev => {
      const next = { ...prev, tts_voice: voiceId }
      playVoiceSample(voiceId, next.tts_speed)
      return next
    })
  }

  const handleSpeedRelease = () => {
    playVoiceSample(settings.tts_voice, settings.tts_speed)
  }


  const fetchSettings = useCallback(async () => {
    try {
      const { data } = await api.get('/users/settings')
      setSettings(data)
      lastSavedSettings.current = JSON.stringify(data)
    } catch {
      toast.error('Error al cargar configuración')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { fetchSettings() }, [fetchSettings])

  // Modelos reales de los proveedores con clave guardada
  const fetchModels = useCallback(async () => {
    try {
      const { data } = await api.get('/users/ai-models')
      setAvailable(data.models || [])
    } catch {
      setAvailable([])
    }
  }, [])
  useEffect(() => { fetchModels() }, [fetchModels])

  const modelCards = available.length
    ? available.map(m => {
        const pc = PROVIDER_CARD[m.provider] || {}
        return { id: m.id, name: m.id, desc: `${pc.label || m.provider} · contexto ${fmtCtx(m.ctx || 0)}`, badge: pc.badge, badgeColor: pc.badgeColor }
      })
    : MODELS

  // Lógica de Auto-Guardado corregida
  useEffect(() => {
    if (!lastSavedSettings.current || loading) return

    const currentStr = JSON.stringify(settings)
    if (currentStr === lastSavedSettings.current) return

    setSyncing(true)
    if (debounceTimer.current) clearTimeout(debounceTimer.current)

    debounceTimer.current = setTimeout(async () => {
        try {
            const toSend = { ...settings }
            // No enviar si es el placeholder de enmascaramiento
            if (settings.gemini_api_key?.includes('...')) delete toSend.gemini_api_key
            if (settings.openai_api_key?.includes('...')) delete toSend.openai_api_key
            if (settings.groq_api_key?.includes('...')) delete toSend.groq_api_key

            await api.put('/users/settings', toSend)
            lastSavedSettings.current = JSON.stringify(settings)
            setSyncing(false)
            console.log("Configuración sincronizada automáticamente")
        } catch (err) {
            console.error("Save failed", err)
            setSyncing(false)
        }
    }, 1000)

    return () => clearTimeout(debounceTimer.current)
  }, [settings, loading])

  const handleTest = async (provider) => {
    const providerCfg = PROVIDERS.find(p => p.key === provider)
    const key = settings[providerCfg.field]
    if (!key && !settings[`has_${provider}`]) {
      return toast.error(`Introduce una clave de ${providerCfg.label} primero`)
    }
    
    // Usamos el primer modelo disponible del proveedor para la prueba
    const testModel = available.find(m => m.provider === provider)?.id || providerCfg.models[0]
    
    setTesting(prev => ({ ...prev, [provider]: 'loading' }))
    const tId = toast.loading(`Probando ${providerCfg.label}...`)
    
    try {
      const { data } = await api.post('/users/test-api', { 
        provider, 
        api_key: key,
        model: testModel
      })
      
      if (data.status === 'success') {
        setTesting(prev => ({ ...prev, [provider]: 'ok' }))
        toast.success(data.message, { id: tId })
        fetchModels()
      } else {
        setTesting(prev => ({ ...prev, [provider]: 'error' }))
        toast.error(data.message || 'Error desconocido', { id: tId })
      }
    } catch (err) {
      setTesting(prev => ({ ...prev, [provider]: 'error' }))
      let msg = 'Error en la prueba'
      
      if (err.response?.data?.detail) {
        const detail = err.response.data.detail
        msg = typeof detail === 'string' ? detail : (Array.isArray(detail) ? detail[0]?.msg : JSON.stringify(detail))
      } else if (err.message) {
        msg = err.message
      }
      
      toast.error(msg, { id: tId })
    }
    setTimeout(() => setTesting(prev => ({ ...prev, [provider]: null })), 5000)
  }

  if (loading) return (
    <div className="api-settings-page loading">
      <Loader2 className="spin" size={24} /> Cargando...
    </div>
  )

  return (
    <div className={embedded ? 'ai-embedded' : 'premium-page'}>
      <div className={embedded ? '' : 'premium-header'}>
        {!embedded && (
          <button className="back-link" onClick={() => navigate('/')}>
            <ArrowLeft size={16} /> Volver
          </button>
        )}
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', width: '100%', maxWidth: '800px', marginBottom: embedded ? '1rem' : 0 }}>
          {!embedded ? (
            <div style={{ display: 'flex', alignItems: 'center', gap: '1rem' }}>
              <Cpu size={32} color="var(--gold)" />
              <h1>Configuración de IA</h1>
            </div>
          ) : <span />}
          <div className={`sync-indicator ${syncing ? 'syncing' : ''}`}>
            {syncing ? (
                <><Loader2 size={16} className="spin" /> Guardando...</>
            ) : (
                <><CheckCircle2 size={16} color="#10b981" /> Sincronizado</>
            )}
          </div>
        </div>
      </div>

      <div style={{ maxWidth: '800px', display: 'grid', gap: '2.5rem' }}>
        <section>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', marginBottom: '1.25rem' }}>
            <Zap size={20} color="var(--gold)" />
            <h3 style={{ margin: 0 }}>Cerebro Predeterminado</h3>
          </div>
          <div className="model-grid-luxury">
            {modelCards.map(model => {
              const isActive = settings.preferred_model === model.id
              return (
                <label key={model.id} className={`luxury-card ${isActive ? 'active' : ''}`}>
                  <input type="radio" name="preferred_model" value={model.id}
                    checked={isActive}
                    onChange={e => setSettings({ ...settings, preferred_model: e.target.value })}
                    style={{ display: 'none' }}
                  />
                  <div className="luxury-card-header">
                    <span className="luxury-name">{model.name}</span>
                    <span className="luxury-badge" style={{ background: model.badgeColor }}>{model.badge}</span>
                  </div>
                  <div className="luxury-desc">{model.desc}</div>
                  {isActive && <div className="luxury-check">PREDETERMINADO ✓</div>}
                </label>
              )
            })}
          </div>
        </section>

        <section>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', marginBottom: '1rem' }}>
            <Key size={20} color="var(--gold)" />
            <h3 style={{ margin: 0 }}>Llaves de Análisis</h3>
          </div>
          <div style={{ display: 'grid', gap: '1.5rem' }}>
            {PROVIDERS.map(prov => {
              const testState = testing[prov.key]
              const hasSaved = settings[`has_${prov.key}`]
              return (
                <div key={prov.key} className={`provider-luxury ${hasSaved ? 'saved' : ''}`}>
                  <div className="provider-header">
                    <div className="provider-info">
                      <div className="provider-title-row">
                        <span className="provider-label">{prov.label}</span>
                        {hasSaved && <span className="provider-saved-badge">ACTIVA ✓</span>}
                      </div>
                      <p className="provider-desc">{prov.description}</p>
                    </div>
                    <a href={prov.link} target="_blank" rel="noreferrer" className="luxury-link">
                      {prov.linkLabel}
                    </a>
                  </div>

                  <div className="provider-input-wrapper">
                    <input
                      type="password"
                      className="luxury-input"
                      value={settings[prov.field] || ''}
                      onChange={e => setSettings({ ...settings, [prov.field]: e.target.value })}
                      placeholder={hasSaved ? '••••••••••••••••••••' : prov.placeholder}
                    />
                    <button
                      type="button"
                      className={`luxury-test-btn ${testState}`}
                      onClick={() => handleTest(prov.key)}
                      disabled={testState === 'loading'}
                    >
                      {testState === 'loading' ? <Loader2 size={14} className="spin" /> : 'Probar'}
                      {testState === 'ok' && ' OK'}
                      {testState === 'error' && ' Error'}
                    </button>
                  </div>
                </div>
              )
            })}
          </div>
        </section>

        <section>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', marginBottom: '1.25rem' }}>
            <Volume2 size={20} color="var(--gold)" />
            <h3 style={{ margin: 0 }}>Lectura de Voz (TTS)</h3>
          </div>
          
          <div style={{ marginBottom: '2rem' }}>
            {[
              { id: 'edge', title: 'Microsoft · gratis, sin clave y sin cuota', note: 'Voces neuronales en español de España. Nunca se agotan; sirven de reserva automática si Gemini u OpenAI se quedan sin cuota.', list: EDGE_VOICES, has: true, falta: '' },
              { id: 'gemini', title: 'Gemini · gratis con tu clave de Gemini', note: 'Voces naturales. La capa gratuita de Google tiene límites diarios; si se agotan, prueba más tarde o elige una voz de OpenAI.', list: GEMINI_VOICES, has: settings.has_gemini, falta: 'Añade tu clave de Gemini más arriba para usar estas voces.' },
              { id: 'openai', title: 'OpenAI · de pago', note: 'Se factura por caracteres leídos con el saldo de tu clave de OpenAI.', list: OPENAI_VOICES, has: settings.has_openai, falta: 'Añade tu clave de OpenAI más arriba para usar estas voces.' },
            ].map(group => (
              <div key={group.id} style={{ marginBottom: '1.5rem', opacity: group.has ? 1 : 0.6 }}>
                <label className="premium-label" style={{ marginBottom: '0.25rem', display: 'block' }}>{group.title}</label>
                <p style={{ fontSize: '0.8rem', margin: '0 0 0.75rem', color: 'var(--mist)' }}>{group.has ? group.note : group.falta}</p>
                <div className="model-grid-luxury" style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(200px, 1fr))' }}>
                  {group.list.map(voice => {
                    const isActive = settings.tts_voice === voice.id
                    return (
                      <label key={voice.id} className={`luxury-card ${isActive ? 'active' : ''}`}>
                        <input type="radio" name="tts_voice" value={voice.id}
                          checked={isActive}
                          onChange={() => handleVoiceChange(voice.id)}
                          style={{ display: 'none' }}
                        />
                        <div className="luxury-card-header">
                          <span className="luxury-name">{voice.name}</span>
                        </div>
                        <div className="luxury-desc">{voice.desc}</div>
                        {isActive && <div className="luxury-check">SELECCIONADA ✓</div>}
                      </label>
                    )
                  })}
                </div>
              </div>
            ))}
            <p style={{ fontSize: '0.8rem', color: 'var(--mist)' }}>Pulsa una voz para oír una muestra. El audio se genera la primera vez que lo escuchas y se guarda para no repetirlo. El podcast usa dos voces (Ana y Carlos); con Gemini, la tuya y otra que le acompaña.</p>
          </div>

          <div>
            <label className="premium-label" style={{ marginBottom: '0.75rem', display: 'block' }}>Velocidad de lectura</label>
            <div style={{ display: 'flex', alignItems: 'center', gap: '1.5rem' }}>
              <input 
                type="range" 
                min="0.5" 
                max="2.0" 
                step="0.1" 
                value={parseFloat(settings.tts_speed || 1.0)} 
                onChange={e => setSettings({ ...settings, tts_speed: e.target.value })}
                onMouseUp={handleSpeedRelease}
                onTouchEnd={handleSpeedRelease}
                className="luxury-slider"
                style={{ flex: 1, accentColor: 'var(--gold)' }}
              />
              <span className="luxury-speed-badge" style={{ 
                background: 'var(--paper-dark)', 
                padding: '0.4rem 0.8rem', 
                borderRadius: '6px', 
                color: 'var(--gold)',
                fontWeight: 'bold',
                minWidth: '3.5rem',
                textAlign: 'center' 
              }}>
                {parseFloat(settings.tts_speed || 1.0).toFixed(1)}x
              </span>
            </div>
          </div>
        </section>

        <section>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', marginBottom: '0.75rem' }}>
            <Zap size={20} color="var(--gold)" />
            <h3 style={{ margin: 0 }}>Resúmenes de capítulos</h3>
          </div>
          <p style={{ fontSize: '0.85rem', color: 'var(--mist)', margin: '0 0 1rem' }}>
            Los resúmenes nuevos cuentan lo que ocurre en cada capítulo (para recordar la lectura), con un pequeño apunte final.
            «Noche de trabajo» arregla los autores (foto, idioma de las ediciones, bibliografías sin repetidos ni antologías, carátulas y
            años que faltan), pide de nuevo la biografía a quien no la tiene y completa los capítulos pendientes de tus libros, con tu clave de IA. Si la IA se queda sin cuota, la cola espera a que
            se restablezca y sigue sola (los libros ya rehechos solo completan lo pendiente).
          </p>
          <button
            className="luxury-test-btn"
            disabled={resumming}
            onClick={async () => {
              if (!window.confirm('Noche de trabajo: se arreglarán los autores (fotos, ediciones, bibliografías, carátulas y años), se pedirá la biografía a los que no la tienen y se completarán los capítulos pendientes. Consume algo de cuota de IA y puede durar horas. ¿Continuar?')) return
              setResumming(true)
              try {
                const { data } = await api.post('/analysis/resummarize-all')
                toast.success(`Arreglando autores en segundo plano (fotos, ediciones y bibliografías). En la cola: ${data.autores} biografías y ${data.completar} libros a completar`, { duration: 9000 })
              } catch (e) {
                toast.error(e.response?.data?.detail || 'No se pudo encolar')
              } finally {
                setResumming(false)
              }
            }}
          >
            {resumming ? 'Encolando…' : 'Noche de trabajo: arreglar autores'}
          </button>
        </section>
      </div>
    </div>
  )
}
