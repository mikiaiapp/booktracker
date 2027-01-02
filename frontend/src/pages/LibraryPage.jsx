import { useNowPlayingBookId } from '../utils/nowPlaying'
import React, { useEffect, useState, useCallback, useRef } from 'react'
import { Link } from 'react-router-dom'
import { motion, AnimatePresence } from 'framer-motion'
import toast from 'react-hot-toast'
import { booksAPI, queueAPI } from '../utils/api'
import { BookOpen, Star, Search, Layers, X, Pause, Play, Trash2, ChevronDown, RefreshCw, Volume2 } from 'lucide-react'
import BookCover, { coverSrc } from '../components/BookCover'
import CoverPicker from '../components/CoverPicker'
import PhaseDots from '../components/PhaseDots'
import './LibraryPage.css'

const STATUS_LABELS = {
  queued:              { label: 'En cola',      cls: 'badge-slate' },
  uploaded:            { label: 'Subido',       cls: 'badge-slate' },
  identifying:         { label: 'Identificando…', cls: 'badge-gold' },
  identified:          { label: 'Identificado', cls: 'badge-green' },
  analyzing_structure: { label: 'Analizando…', cls: 'badge-gold' },
  structured:          { label: 'Estructurado', cls: 'badge-green' },
  summarizing:         { label: 'Resumiendo…', cls: 'badge-gold' },
  analyzed:            { label: 'Analizado',   cls: 'badge-green' },
  generating_podcast:  { label: 'Podcast…',    cls: 'badge-gold' },
  complete:            { label: 'Completo',    cls: 'badge-green' },
  incomplete:          { label: 'A medias',    cls: 'badge-gold' },
  duplicate:           { label: 'Posible duplicado', cls: 'badge-rust' },
  error:               { label: 'Error',       cls: 'badge-rust' },
}

const PHASE_LABELS = {
  queued:   'En cola',
  starting: 'Iniciando…',
  phase1:   'Ficha del libro',
  phase2:   'Capítulos',
  phase3:   'Resúmenes',
  phase4:   'Personajes',
  phase5:   'Ensayo y mapa mental',
  phase6:   'Podcast',
  phase7:   'Autor',
  phase3b:  'Análisis final', // legacy
  podcast:  'Podcast',
}

const READ_FILTERS = ['all', 'to_read', 'reading', 'read', 'shared']
const READ_LABELS  = { all: 'Todos', to_read: 'Por leer', reading: 'Leyendo', read: 'Leídos', shared: 'Compartidos' }

const ANALYSIS_GROUPS = {
  analyzed:   { label: 'Analizados', statuses: ['complete'] },
  incomplete: { label: 'A medias',   statuses: ['incomplete'] },
  processing: { label: 'Procesando', statuses: ['identifying', 'analyzing_structure', 'analyzing', 'summarizing', 'generating_podcast', 'uploaded', 'queued'] },
  identified: { label: 'Identificados', statuses: ['identified', 'structured'] },
  pending:    { label: 'Pendientes',  statuses: ['duplicate', 'error'] },
}

// ── Componente barra de progreso compacta ─────────────────────
function MiniProgress({ pct, phase }) {
  return (
    <div className="mini-progress-wrap">
      <div className="mini-progress-bar" style={{ width: `${pct}%` }} />
      <span className="mini-progress-label">{PHASE_LABELS[phase] || phase}</span>
    </div>
  )
}

// ── Panel lateral de cola ─────────────────────────────────────
function QueuePanel({ onClose, books }) {
  const [state, setState]       = useState(null)
  const [loading, setLoading]   = useState(false)
  const intervalRef             = useRef(null)

  const refresh = useCallback(async () => {
    try {
      const { data } = await queueAPI.get()
      setState(data)
    } catch { /* silencioso */ }
  }, [])

  useEffect(() => {
    refresh()
    intervalRef.current = setInterval(refresh, 2000)
    return () => clearInterval(intervalRef.current)
  }, [refresh])

  const handlePause = async () => {
    setLoading(true)
    try {
      if (state?.paused) {
        await queueAPI.resume()
        toast('Cola reanudada', { icon: '▶️' })
      } else {
        await queueAPI.pause()
        toast('Cola pausada', { icon: '⏸' })
      }
      await refresh()
    } finally { setLoading(false) }
  }

  const handleClearAll = async () => {
    if (!window.confirm('¿Parar todos los procesos en curso? Los libros quedarán en su último estado guardado.')) return
    setLoading(true)
    try {
      // 1. Limpiar cola Redis (nuevo sistema)
      await queueAPI.clear().catch(() => {})
      // 2. Resetear estado de libros legacy en BD
      const legacyBooks = books.filter(b =>
        PROCESSING_STATUSES.includes(b.status) &&
        b.id !== state?.active &&
        !(state?.queue || []).some(e => e.book_id === b.id)
      )
      await Promise.all(legacyBooks.map(b =>
        import('../utils/api').then(({ analysisAPI }) =>
          analysisAPI.cancel(b.id).catch(() => {})
        )
      ))
      toast.success('Procesos detenidos. Recarga la página en unos segundos.')
      await refresh()
    } catch { toast.error('Error al parar los procesos') }
    finally { setLoading(false) }
  }

  const handleCancel = async (bookId, title) => {
    if (!confirm(`¿Detener y eliminar de la cola "${title}"?`)) return
    try {
      const { analysisAPI } = await import('../utils/api')
      await analysisAPI.cancel(bookId)
      toast(`Proceso de «${title}» detenido`, { icon: '✕' })
      await refresh()
    } catch { toast.error('Error al cancelar') }
  }

  // Tocar una bola de fase: rehace ese apartado (y los que dependen de él)
  const rehacerFase = async (book, fase) => {
    if (!book || book.is_shared) return
    const aviso = {
      ficha: 'la ficha (sinopsis, portada y autor)',
      capitulos: 'los resúmenes de todos los capítulos y, después, personajes, resumen global, mapa y podcast',
      personajes: 'los personajes y, después, resumen global, mapa y podcast',
      resumen: 'el resumen global y el mapa mental (y el podcast)',
      mapa: 'el resumen global y el mapa mental (y el podcast)',
      podcast: 'el podcast',
    }[fase.key]
    if (!confirm(`Rehacer ${aviso} de «${book.title}».\n\nUsa la IA y consume cuota. ¿Continuar?`)) return
    try {
      const { analysisAPI } = await import('../utils/api')
      await analysisAPI.redoFrom(book.id, fase.key)
      toast.success(`Rehaciendo «${fase.label}» de «${book.title}»`)
      await load()
    } catch { toast.error('No se pudo rehacer este apartado') }
  }

  // Construir lista unificada: activo primero, luego cola
  const getTitle = (bookId) => {
    const info = state?.infos?.[bookId]
    if (info?.title) return info.title
    const book = books.find(b => b.id === bookId)
    return book?.title || bookId
  }

  const activeId  = state?.active
  const queueList = state?.queue || []

  // Libros procesando en BD fuera de la cola Redis (sistema legacy)
  const legacyCount = books.filter(b =>
    PROCESSING_STATUSES.includes(b.status) &&
    b.id !== activeId &&
    !queueList.some(e => e.book_id === b.id)
  ).length

  const totalCount = (activeId ? 1 : 0) + queueList.length + legacyCount
  const isEmpty = totalCount === 0

  return (
    <motion.div
      className="queue-panel"
      initial={{ x: '100%', opacity: 0 }}
      animate={{ x: 0, opacity: 1 }}
      exit={{ x: '100%', opacity: 0 }}
      transition={{ type: 'spring', stiffness: 300, damping: 30 }}
    >
      {/* Cabecera */}
      <div className="queue-header">
        <div className="queue-header-left">
          <Layers size={16} />
          <span>Cola de análisis</span>
          {!isEmpty && (
            <span className="queue-count-badge">{totalCount}</span>
          )}
        </div>
        <div className="queue-header-actions">
          {!isEmpty && (
            <>
              <button
                className={`queue-action-btn ${state?.paused ? 'resume' : 'pause'}`}
                onClick={handlePause}
                disabled={loading}
                title={state?.paused ? 'Reanudar cola' : 'Pausar nuevos procesos'}
              >
                {state?.paused ? <Play size={14} /> : <Pause size={14} />}
                {state?.paused ? 'Reanudar' : 'Pausar'}
              </button>
              <button
                className="queue-action-btn danger"
                onClick={handleClearAll}
                disabled={loading}
                title="Parar y vaciar todos los procesos"
              >
                <Trash2 size={14} />
                Parar todo
              </button>
            </>
          )}
          <button className="queue-close-btn" onClick={onClose} title="Cerrar">
            <X size={16} />
          </button>
        </div>
      </div>

      {/* Estado pausa */}
      {state?.paused && (
        <div className="queue-paused-banner">
          ⏸ Cola pausada — el libro activo termina; el siguiente esperará
        </div>
      )}

      {/* Contenido */}
      <div className="queue-body">
        {(() => {
          // Libros procesando en BD pero no en cola Redis (sistema antiguo o recién arrancados)
          const legacyBooks = books.filter(b =>
            PROCESSING_STATUSES.includes(b.status) &&
            b.id !== activeId &&
            !queueList.some(e => e.book_id === b.id)
          )
          const totalVisible = (activeId ? 1 : 0) + queueList.length + legacyBooks.length

          if (totalVisible === 0) return (
            <div className="queue-empty">
              <Layers size={32} strokeWidth={1} />
              <p>La cola está vacía</p>
              <p className="queue-empty-sub">Los libros que subas se analizarán de uno en uno</p>
            </div>
          )

          return (
            <div className="queue-list">
              {/* Libro activo (nuevo sistema) */}
              {activeId && (() => {
                const info  = state?.infos?.[activeId] || {}
                const title = getTitle(activeId)
                const pct   = parseInt(info.pct || 0)
                const phase = info.phase || 'starting'
                const msg   = info.msg || ''
                return (
                  <div key={activeId} className="queue-item active">
                    <div className="queue-item-header">
                      <div className="queue-item-status-dot active" />
                      <span className="queue-item-label">Procesando</span>
                      <div className="queue-item-spinner" />
                      <button className="queue-item-cancel-btn" onClick={() => handleCancel(activeId, title)} title="Parar proceso">
                        <X size={12} />
                      </button>
                    </div>
                    <div className="queue-item-title">
                      {title}
                      {info.model && <span className="queue-item-model">{info.model}</span>}
                    </div>
                    {/rehacer res[uú]menes/i.test(title) ? (
                      <div className="queue-item-detail">
                        Añadiendo el «Apunte» (análisis de 2-3 frases) a los resúmenes de capítulo de este libro. El libro sigue analizado; no se vuelve a resumir nada.
                      </div>
                    ) : (
                      <PhaseDots book={books.find(b => b.id === activeId)} phase={phase} pct={pct} labels onPhase={(f) => rehacerFase(books.find(b => b.id === activeId), f)} />
                    )}
                    <MiniProgress pct={pct} phase={phase} />
                    <div className="queue-item-msg">{msg}</div>
                    {info.detail && <div className="queue-item-detail">{info.detail}</div>}
                    {(() => {
                      const ago = Math.max(0, Math.round((state?.now || 0) - parseFloat(info.ts || 0)))
                      if (!state?.now || !info.ts) return null
                      const stale = ago > 120
                      return (
                        <div className={`queue-item-activity ${stale ? 'stale' : ''}`}>
                          {stale ? `⚠ Sin novedades desde hace ${Math.floor(ago / 60)} min` : `● Activo · última actividad hace ${ago} s`}
                        </div>
                      )
                    })()}
                  </div>
                )
              })()}

              {/* Libros legacy procesando (sistema anterior al queue manager) */}
              {legacyBooks.map(book => {
                const info = state?.infos?.[book.id] || {}
                const msg = info.msg || (STATUS_LABELS[book.status]?.label || book.status) + ' · Para parar: reinicia el worker'
                const pct = parseInt(info.pct || 0)
                const phase = info.phase || 'starting'
                return (
                  <div key={book.id} className="queue-item active legacy">
                    <div className="queue-item-header">
                      <div className="queue-item-status-dot active" />
                      <span className="queue-item-label">Recuperando… (se añade a la cola)</span>
                      <div className="queue-item-spinner" />
                      <button className="queue-item-cancel-btn" onClick={() => handleCancel(book.id, book.title)} title="Parar proceso">
                        <X size={12} />
                      </button>
                    </div>
                    <div className="queue-item-title">
                      {book.title}
                      {info.model && <span className="queue-item-model">{info.model}</span>}
                    </div>
                    {info.phase && <MiniProgress pct={pct} phase={phase} />}
                    <div className="queue-item-msg">{msg}</div>
                  </div>
                )
              })}

              {/* Cola pendiente (nuevo sistema) */}
              {queueList.map((entry, idx) => {
                const title = getTitle(entry.book_id)
                return (
                  <div key={entry.book_id} className="queue-item pending">
                    <div className="queue-item-header">
                      <div className="queue-item-status-dot pending" />
                      <span className="queue-item-label">#{idx + 1} en cola</span>
                      <button
                        className="queue-item-cancel-btn"
                        onClick={() => handleCancel(entry.book_id, title)}
                        title="Quitar de la cola"
                      >
                        <X size={12} />
                      </button>
                    </div>
                    <div className="queue-item-title">{title}</div>
                    <div className="queue-item-msg" style={{ color: 'var(--mist)', fontSize: '0.75rem' }}>
                      Esperando turno…
                    </div>
                  </div>
                )
              })}
            </div>
          )
        })()}
      </div>
    </motion.div>
  )
}

const sinTildesBusq = (t) => (t || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim()
const PROCESSING_STATUSES = ['queued','identifying','analyzing_structure','analyzing','summarizing','generating_podcast','uploaded']

// ── Página principal ──────────────────────────────────────────
export default function LibraryPage() {
  const [books, setBooks]               = useState([])
  const [loading, setLoading]           = useState(true)
  const [search, setSearch]             = useState('')
  const [filter, setFilter]             = useState('all')
  const [coverPickerBook, setCoverPickerBook] = useState(null)
  const [coverKeys, setCoverKeys]       = useState({}) // { [bookId]: timestamp } para forzar re-render de portada
  const nowPlayingId = useNowPlayingBookId()   // libro que está sonando (lecturas o podcast)
  const [queueOpen, setQueueOpen]       = useState(false)
  const [analysisFilter, setAnalysisFilter] = useState('all')
  const [queueState, setQueueState]     = useState(null)
  const queueIntervalRef                = useRef(null)

  const refreshQueue = useCallback(async () => {
    try {
      const { data } = await queueAPI.get()
      setQueueState(data)
    } catch { /* silencioso */ }
  }, [])

  useEffect(() => {
    refreshQueue()
    queueIntervalRef.current = setInterval(refreshQueue, 3000)
    return () => clearInterval(queueIntervalRef.current)
  }, [refreshQueue])

  const legacyProcessing = books.filter(b => PROCESSING_STATUSES.includes(b.status))
  // Mismo recuento que el panel de la cola. Un libro en proceso debería estar siempre en la cola; si alguno no lo está
  // (huérfano), el servidor lo vuelve a encolar en cuanto lo detecta y mientras tanto se cuenta una sola vez
  const queueCount       = new Set([
    queueState?.active,
    ...(queueState?.queue || []).map(e => e.book_id),
    ...legacyProcessing.map(b => b.id),
  ].filter(Boolean)).size
  // Solo consideramos "activo" si hay algo en el worker real o un libro legacy en estado de trabajo directo
  const queueIsActive    = !!queueState?.active || legacyProcessing.some(b => 
    !['uploaded', 'queued'].includes(b.status)
  )
  const queueIsPaused    = queueState?.paused

  const load = async (isManual = false) => {
    try {
      if (isManual) setLoading(true)
      const { data } = await booksAPI.list()
      setBooks(data)
      
      // Sincronizar cola global
      const q = await queueAPI.get()
      setQueueState(q.data)
      
      if (isManual) toast.success('Biblioteca sincronizada')
    } catch (err) {
      console.error("[DEBUG] Error al cargar biblioteca:", err)
      if (isManual) toast.error('Error al sincronizar')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    load()
    const interval = setInterval(() => {
      setBooks(prev => {
        const processing = prev.some(b =>
          ['queued','uploading','identifying','analyzing_structure',
           'summarizing','generating_podcast'].includes(b.status)
        )
        if (processing) load()
        return prev
      })
    }, 4000)
    return () => clearInterval(interval)
  }, [])

  // Depuración: ver qué libros están llegando realmente
  console.log("DEBUG: Libros recibidos de la API:", books.length);
  if (books.length > 0) {
    console.log("Ejemplo de libro:", books[0]);
  }

  // Filtrado: Excluir explícitamente los libros que son solo bibliografía (shell)
  const allBooks = books.filter(b => 
    b.status !== 'shell' && 
    b.status !== 'shell_error' &&
    b.status !== 'biblio' // Por si acaso hay algún otro estado legado
  )

  console.log("DEBUG: Libros tras filtrado:", allBooks.length);

  const filtered = allBooks
    .filter(b => {
      if (filter === 'all') return true
      if (filter === 'shared') return b.is_shared === true
      return b.read_status === filter
    })
    .filter(b => {
      if (analysisFilter === 'all') return true
      const group = ANALYSIS_GROUPS[analysisFilter]
      if (group) return group.statuses.includes(b.status)
      return true
    })
    .filter(b => {   // sin tildes ni mayúsculas; todas las palabras, en título o autor, en cualquier orden
      const q = sinTildesBusq(search).split(/\s+/).filter(Boolean)
      if (!q.length) return true
      const hay = sinTildesBusq(`${b.title || ''} ${b.author || ''}`)
      return q.every(w => hay.includes(w))
    })
    // Por fecha de publicación: el más moderno primero; sin fecha al final
    .sort((a, b) => (b.year || 0) - (a.year || 0) || (a.title || '').localeCompare(b.title || ''))

  const totalReal = allBooks.length

  return (
    <>
    <div className="library-page">
      <div className="library-header">
        <div>
          <h1>Mi Biblioteca</h1>
          <p className="library-sub">
            {totalReal} {totalReal === 1 ? 'libro' : 'libros'}
          </p>
        </div>
        <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem', alignItems: 'flex-end' }}>
          {queueCount > 0 && (
            <button
              className={`queue-header-btn ${queueIsActive && !queueIsPaused ? 'processing' : ''} ${queueIsPaused ? 'paused' : ''}`}
              onClick={() => setQueueOpen(true)}
              title="Ver cola de análisis"
            >
              <Layers size={14} />
              <span>{queueIsPaused ? 'Pausado' : queueIsActive ? 'Analizando…' : 'En cola'}</span>
              <span className="queue-header-btn-count">{queueCount}</span>
            </button>
          )}
          <Link to="/upload" className="btn-upload">+ Añadir libro</Link>
        </div>
      </div>

      <div className="library-controls">
        <div className="search-wrap">
          <Search size={16} />
          <input
            type="text" placeholder="Buscar por título o autor…"
            value={search} onChange={e => setSearch(e.target.value)}
          />
        </div>
        <button 
          className="sync-btn" 
          onClick={() => load(true)} 
          title="Sincronizar ahora"
          disabled={loading}
        >
          <RefreshCw size={18} className={loading ? 'spinning' : ''} />
        </button>
        <div className="filter-tabs">
          {READ_FILTERS.map(f => (
            <button key={f} className={`filter-tab ${filter === f ? 'active' : ''}`}
              onClick={() => setFilter(f)}>
              {READ_LABELS[f]}
            </button>
          ))}
        </div>
      </div>

      {/* Segunda fila: filtro de estado de análisis dinámico */}
      <div className="analysis-filter-row">
        <span className="analysis-filter-label">Estado</span>
        <div className="filter-tabs analysis-tabs">
          {/* Botón "Todos" */}
          <button
            className={`filter-tab ${analysisFilter === 'all' ? 'active' : ''}`}
            onClick={() => setAnalysisFilter('all')}
          >
            Todos
            <span className="analysis-tab-count">{allBooks.length}</span>
          </button>

          {/* Filtros dinámicos basados en los libros actuales */}
          {Object.entries(ANALYSIS_GROUPS).map(([key, group]) => {
            const count = allBooks.filter(b => group.statuses.includes(b.status)).length
            if (count === 0) return null
            return (
              <button
                key={key}
                className={`filter-tab ${analysisFilter === key ? 'active' : ''} analysis-tab-${key}`}
                onClick={() => setAnalysisFilter(key)}
              >
                {group.label}
                <span className="analysis-tab-count">{count}</span>
              </button>
            )
          })}
        </div>
      </div>

      {loading ? (
        <div className="books-grid">
          {[...Array(6)].map((_, i) => (
            <div key={i} className="book-card-skeleton">
              <div className="skeleton" style={{ height: 200 }} />
              <div className="skeleton" style={{ height: 16, marginTop: 12, width: '70%' }} />
              <div className="skeleton" style={{ height: 12, marginTop: 8, width: '50%' }} />
            </div>
          ))}
        </div>
      ) : filtered.length === 0 ? (
        <div className="empty-state">
          <BookOpen size={48} strokeWidth={1} />
          <h3>No hay libros aquí</h3>
          <p>{search ? 'No se encontraron resultados' : 'Empieza subiendo tu primer libro'}</p>
          {!search && <Link to="/upload" className="btn-upload">Añadir libro</Link>}
        </div>
      ) : (
        <div className="books-grid">
          {filtered.map((book, i) => (
            <motion.div
              key={book.id}
              initial={{ opacity: 0, y: 16 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: i * 0.05 }}
            >
              <Link to={`/book/${book.id}`} className="book-card">
                <div className={`book-cover ${book.status === 'shell' || book.status === 'shell_error' ? 'is-shell' : ''}`}>
                  <BookCover
                    key={coverKeys[book.id] || book.id}
                    src={coverSrc(book)}
                    isbn={book.isbn}
                    title={book.title}
                    author={book.author}
                    alt={book.title}
                    fill
                  />
                  {String(nowPlayingId) === String(book.id) && (
                    <span className="cover-sound" title="Sonando ahora"><Volume2 size={16} /></span>
                  )}
                  <button
                    className="cover-change-btn"
                    onClick={e => { e.preventDefault(); setCoverPickerBook(book) }}
                    title="Cambiar portada"
                  >✏</button>
                  <div className="cover-status">
                    {book.is_shared ? (
                      <span className="cover-badge shared-badge-tag" style={{background: 'var(--ink)', color: 'var(--gold)', border: '1px solid var(--gold)', boxShadow: '0 2px 8px rgba(0,0,0,0.2)'}}>👥 Compartido</span>
                    ) : (queueState?.active === book.id || (queueState?.queue || []).some(e => e.book_id === book.id)) && !['shell', 'shell_error'].includes(book.status) ? (
                      /\b(cuota|agotad)/i.test(`${queueState?.infos?.[book.id]?.msg || ''} ${queueState?.infos?.[book.id]?.model || ''}`)
                        ? <span className="cover-badge processing" style={{background: '#b56b00', color: 'white'}}>⏸ En pausa · cuota</span>
                        : <span className="cover-badge processing">En curso…</span>
                    ) : book.status === 'complete' ? (
                      <span className="cover-badge analyzed">✦ Analizado</span>
                    ) : book.status === 'queued' ? (
                      <span className="cover-badge queued">En cola</span>
                    ) : (book.status === 'shell' || book.status === 'shell_error') ? (
                      <span className="cover-badge shell">Solo ficha</span>
                    ) : book.status === 'incomplete' ? (
                      <span className="cover-badge processing" style={{background: 'var(--rust)', color: 'white'}}>A medias</span>
                    ) : ['summarizing','analyzing_structure','identifying', 'analyzing', 'generating_podcast'].includes(book.status) ? (
                      <span className="cover-badge processing">Procesando…</span>
                    ) : book.phase1_done ? (
                      <span className="cover-badge identified">Identificado</span>
                    ) : null}
                    {(() => {
                      // Bolas de fase para los libros que se están analizando o quedaron a medias
                      const qi = queueState?.infos?.[book.id]
                      const inQueue = queueState?.active === book.id || (queueState?.queue || []).some(e => e.book_id === book.id)
                      const show = !book.is_shared && book.status !== 'complete' && !['shell', 'shell_error'].includes(book.status) &&
                        (inQueue || book.status === 'incomplete' || PROCESSING_STATUSES.includes(book.status))
                      return show ? (
                        <div className="cover-phase-dots">
                          <PhaseDots book={book} phase={queueState?.active === book.id ? qi?.phase : null} pct={parseInt(qi?.pct || 0)} small onPhase={(f) => rehacerFase(book, f)} />
                        </div>
                      ) : null
                    })()}
                  </div>
                  {(book.status === 'shell' || book.status === 'shell_error') && (
                    <div className="shell-overlay" />
                  )}
                  {/* Etiqueta de ledo/leyendo discreta sobre la imagen si se desea, o nada para limpieza total */}
                  <div className="read-status-overlay">
                    <span className={`read-dot ${book.read_status}`} />
                  </div>
                </div>
              </Link>
            </motion.div>
          ))}
        </div>
      )}
    </div>

    {/* Panel lateral de cola */}
    <AnimatePresence>
      {queueOpen && (
        <>
          <motion.div
            className="queue-overlay"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            onClick={() => setQueueOpen(false)}
          />
          <QueuePanel onClose={() => setQueueOpen(false)} books={books} />
        </>
      )}
    </AnimatePresence>

    {/* CoverPicker */}
    {coverPickerBook && (
      <CoverPicker
        book={coverPickerBook}
        onSelect={async (url) => {
          const bookId = coverPickerBook.id
          try {
            const res = await booksAPI.updateCover(bookId, url)
            setBooks(prev => prev.map(b =>
              b.id === bookId
                ? { ...b, cover_url: res.data.cover_url, cover_local: res.data.cover_local }
                : b
            ))
            setCoverKeys(prev => ({ ...prev, [bookId]: Date.now() }))
            toast.success('Portada actualizada')
            await load()
          } catch { toast.error('Error al guardar la portada') }
          setCoverPickerBook(null)
        }}
        onUpload={async (file) => {
          const bookId = coverPickerBook.id
          const previewUrl = URL.createObjectURL(file)
          try {
            const res = await booksAPI.uploadCover(bookId, file)
            setBooks(prev => prev.map(b =>
              b.id === bookId
                ? { ...b, cover_local: res.data.cover_local, cover_url: previewUrl }
                : b
            ))
            setCoverKeys(prev => ({ ...prev, [bookId]: Date.now() }))
            toast.success('Portada actualizada')
            await load()
            URL.revokeObjectURL(previewUrl)
          } catch {
            URL.revokeObjectURL(previewUrl)
            toast.error('Error al subir la imagen')
          }
          setCoverPickerBook(null)
        }}
        onClose={() => setCoverPickerBook(null)}
      />
    )}
    </>
  )
}
