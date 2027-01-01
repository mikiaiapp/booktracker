import React, { useEffect, useState, useCallback } from 'react'
import { Link, useNavigate, useLocation } from 'react-router-dom'
import { motion, AnimatePresence } from 'framer-motion'
import toast from 'react-hot-toast'
import { authorsAPI, shellAPI, booksAPI, taskAPI } from '../utils/api'
import { BookOpen, User, ExternalLink, Plus } from 'lucide-react'
import BookCover, { coverSrc } from '../components/BookCover'
import './AuthorsPage.css'

export default function AuthorsPage() {
  const [authors, setAuthors] = useState([])
  const [loading, setLoading] = useState(true)
  const [selected, setSelected] = useState(null)
  const [creating, setCreating] = useState({})
  const [reidentifying, setReidentifying] = useState(false)
  const [refreshingBook, setRefreshingBook] = useState({})
  const navigate = useNavigate()
  const location = useLocation()

  // selectedRef permite que load siempre acceda al selected actual sin ser una dep
  const selectedRef = React.useRef(selected)
  React.useEffect(() => { selectedRef.current = selected }, [selected])

  const load = useCallback(async () => {
    try {
      const r = await authorsAPI.list()
      setAuthors(r.data)
      const cur = selectedRef.current
      if (cur) {
        const updated = r.data.find(a => a.name === cur.name)
        if (updated) setSelected(updated)
      }
    } finally {
      setLoading(false)
    }
  }, [])  // sin dependencias — usa selectedRef

  useEffect(() => {
    authorsAPI.list().then(r => {
      setAuthors(r.data)
      setLoading(false)
      // Si venimos desde la ficha de un libro, seleccionar el autor automáticamente
      const targetAuthor = location.state?.author
      if (targetAuthor) {
        const found = r.data.find(a => a.name === targetAuthor)
        if (found) setSelected(found)
      }
    }).catch(() => setLoading(false))
  }, [])

  // Al seleccionar un autor, crea automáticamente fichas para todos los libros
  // de su bibliografía que aún no estén en la app
  const handleSelectAuthor = (author) => {
    setSelected(author)
  }

  const handleReidentifyAuthor = async (authorName) => {
    setReidentifying(true)
    try {
      const { data } = await authorsAPI.reidentify(authorName)
      toast('Actualizando autor y bibliografía…', { icon: '⏳' })

      // Polling cada 4s hasta que Celery confirme que terminó (máx 3 minutos)
      await taskAPI.pollUntilDone(data.task_id, {
        interval: 4000,
        timeout: 180000,
        onPoll: () => load(),   // actualizar UI en cada ciclo
      })

      await load()
      toast.success('Autor actualizado correctamente')
    } catch (e) {
      toast.error('Error al actualizar el autor')
    } finally {
      setReidentifying(false)
    }
  }

  const handleRefreshBook = async (bookId) => {
    setRefreshingBook(r => ({ ...r, [bookId]: true }))
    try {
      await authorsAPI.reidentifyBook(bookId)
      toast('Actualizando información del libro…', { icon: '🔄' })
      // Poll hasta que termine
      setTimeout(async () => {
        await load()
        setRefreshingBook(r => ({ ...r, [bookId]: false }))
      }, 8000)
    } catch {
      toast.error('Error al actualizar el libro')
      setRefreshingBook(r => ({ ...r, [bookId]: false }))
    }
  }

  const [mergeMode, setMergeMode] = useState(false)
  const [mergeSelected, setMergeSelected] = useState([]) // max 2
  const [merging, setMerging] = useState(false)
  const [mergeDialog, setMergeDialog] = useState(null) // { a, b } → elegir cuál es canónico
  const [biblioFilter, setBiblioFilter] = useState('all') // 'all' | 'analyzed' | 'unanalyzed'
  const [deletingBook, setDeletingBook] = useState({})
  const [deduping, setDeduping] = useState(false)
  const [deletingAuthor, setDeletingAuthor] = useState(false)

  const handleDeleteAuthor = async (authorName, hasAnalyzed) => {
    if (hasAnalyzed) {
      toast('No se puede borrar un autor con libros analizados', { icon: '⚠️' })
      return
    }
    if (!window.confirm(`¿Borrar al autor "${authorName}" y todos sus libros? Esta acción no se puede deshacer.`)) return
    setDeletingAuthor(true)
    try {
      const { data } = await authorsAPI.deleteAuthor(authorName)
      toast.success(`Autor eliminado (${data.deleted_books} libro${data.deleted_books !== 1 ? 's' : ''} borrado${data.deleted_books !== 1 ? 's' : ''})`)
      setSelected(null)
      await load()
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Error al eliminar el autor')
    } finally {
      setDeletingAuthor(false)
    }
  }

  const handleDedupAll = async () => {
    setDeduping(true)
    try {
      const { data } = await authorsAPI.dedupAll()
      const parts = []
      if (data.books_deleted > 0) parts.push(`${data.books_deleted} libro${data.books_deleted !== 1 ? 's' : ''} duplicado${data.books_deleted !== 1 ? 's' : ''} eliminado${data.books_deleted !== 1 ? 's' : ''}`)
      if (data.authors_merged > 0) parts.push(`${data.authors_merged} autor${data.authors_merged !== 1 ? 'es' : ''} unificado${data.authors_merged !== 1 ? 's' : ''}`)
      if (parts.length > 0) {
        toast.success(parts.join(' · '))
      } else {
        toast('No se encontraron duplicados', { icon: 'ℹ️' })
      }
      await load()
    } catch {
      toast.error('Error al limpiar duplicados')
    } finally {
      setDeduping(false)
    }
  }

  const toggleMergeSelect = (author) => {
    setMergeSelected(prev => {
      const exists = prev.find(a => a.name === author.name)
      if (exists) return prev.filter(a => a.name !== author.name)
      if (prev.length >= 2) return prev // máximo 2
      return [...prev, author]
    })
  }

  const handleMergeClick = () => {
    if (mergeSelected.length === 2) {
      setMergeDialog({ a: mergeSelected[0], b: mergeSelected[1] })
    }
  }

  const handleMergeConfirm = async (canonical, redundant) => {
    setMergeDialog(null)
    setMerging(true)
    try {
      await authorsAPI.merge(redundant.name, canonical.name)
      toast.success(`"${redundant.name}" fusionado en "${canonical.name}"`)
      setMergeMode(false)
      setMergeSelected([])
      await load()
    } catch {
      toast.error('Error al fusionar autores')
    } finally {
      setMerging(false)
    }
  }

  const cancelMerge = () => {
    setMergeMode(false)
    setMergeSelected([])
    setMergeDialog(null)
  }

  const handleDeleteBook = async (book) => {
    if (book.phase3_done || book.status === 'complete') {
      toast('No se puede borrar un libro analizado', { icon: '⚠️' })
      return
    }
    if (!window.confirm(`¿Borrar "${book.title}"? Esta acción no se puede deshacer.`)) return
    setDeletingBook(d => ({ ...d, [book.id]: true }))
    try {
      await booksAPI.delete(book.id)
      toast.success(`"${book.title}" eliminado`)
      await load()
    } catch {
      toast.error('Error al eliminar el libro')
    } finally {
      setDeletingBook(d => ({ ...d, [book.id]: false }))
    }
  }

  // Clave de título para comparar: sin tildes, sin «edición…», sin paréntesis ni artículos (espejo del backend)
  const normTitle = (t) => {
    if (!t) return ''
    let s = t.toLowerCase().trim()
    s = s.split(' / ')[0].replace(/\s[-–—]\s.*$/, '')
    s = s.replace(/\([^)]*\)|\[[^\]]*\]/g, ' ')
    s = s.replace(/\b(nueva|nuevo|segunda|tercera|primera|edici[oó]n|ilustrad[ao]|bolsillo|especial|aniversario|revisad[ao]|ampliad[ao]|definitiv[ao]|edition|pocket)\b.*$/i, '')
    s = s.normalize('NFD').replace(/[\u0300-\u036f]/g, '')
    s = s.replace(/[^a-z0-9 ]+/g, ' ')
    s = s.replace(/\b(novela|roman|novel|libro)\b/g, '')
    s = s.trim().replace(/^(el|la|los|las|un|una|the|a|an|le|les|l|der|die|das|il|els)\s+(?=\S)/, '')
    return s.replace(/\s+/g, ' ').trim()
  }

  // ISBN normalizado a 13 dígitos (los ISBN-10 se convierten) para comparar la misma edición sin falsos positivos
  const isbn13 = (isbn) => {
    const d = String(isbn || '').replace(/[^0-9Xx]/g, '').toUpperCase()
    if (d.length === 13) return d
    if (d.length === 10 && /^\d{9}[\dX]$/.test(d)) {
      const core = '978' + d.slice(0, 9)
      const sum = [...core].reduce((a, c, i) => a + Number(c) * (i % 2 === 0 ? 1 : 3), 0)
      return core + String((10 - (sum % 10)) % 10)
    }
    return ''
  }

  // Todos los títulos e ISBN con los que se conoce una obra de la bibliografía
  const itemTitles = (item) => typeof item === 'string' ? [item] : [item.title, ...(item.aliases || [])]
  const itemIsbns = (item) => typeof item === 'string' ? [] : [item.isbn, ...(item.isbns || [])].map(isbn13).filter(Boolean)

  // Distancia de edición normalizada (0 = iguales): «la núvia gitana» ≈ «la novia gitana»
  const editDist = (a, b) => {
    const m = a.length, n = b.length
    if (!m || !n) return 1
    let prev = Array.from({ length: n + 1 }, (_, j) => j)
    for (let i = 1; i <= m; i++) {
      const cur = [i]
      for (let j = 1; j <= n; j++) cur[j] = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1))
      prev = cur
    }
    return prev[n] / Math.max(m, n)
  }

  // Comprueba si una obra de la bibliografía ya está en la app (por ISBN, título, alias/traducciones o título casi idéntico)
  const isAlreadyInApp = (item, books) => {
    const isbns = new Set(itemIsbns(item))
    const titles = new Set(itemTitles(item).map(normTitle).filter(Boolean))
    return books.some(b => {
      const bi = isbn13(b.isbn)
      if (bi && isbns.has(bi)) return true
      const bt = normTitle(b.title || '')
      if (!bt) return false
      if (titles.has(bt)) return true
      return bt.length >= 8 && [...titles].some(t => t.length >= 8 && !/\d/.test(t + bt) && editDist(t, bt) <= 0.12)
    })
  }

  // Libros de la biblioteca sin repetir la misma obra: si hay una ficha vacía («sin archivo procesado», p. ej. creada desde
  // la bibliografía en otro idioma o con un punto en el título) y la misma obra ya está analizada o tiene archivo, solo se ve la buena
  const uniqueBooks = (books) => {
    const score = (b) => (b.status === 'complete' || b.phase3_done ? 4 : 0) + (b.file_path ? 2 : 0) + (b.status !== 'shell' && b.status !== 'shell_error' ? 1 : 0)
    const byKey = new Map()
    const out = []
    for (const b of books || []) {
      const key = normTitle(b.title || '') || `id:${b.id}`
      const isbn = isbn13(b.isbn)
      const prev = byKey.get(key) || (isbn && byKey.get('i:' + isbn))
      if (prev) {
        if (score(b) > score(prev)) out[out.indexOf(prev)] = b, byKey.set(key, b), isbn && byKey.set('i:' + isbn, b)
        continue
      }
      byKey.set(key, b)
      if (isbn) byKey.set('i:' + isbn, b)
      out.push(b)
    }
    return out
  }

  // Bibliografía sin duplicados (también la ya guardada antes): una entrada por obra
  const uniqueBiblio = (list) => {
    const out = []
    const byKey = new Map()
    const byIsbn = new Map()
    for (const raw of list || []) {
      const item = typeof raw === 'string' ? { title: raw } : raw
      if (!item?.title || !item.title.trim() || item.title.length > 110) continue   // vacío o una frase explicativa colada como título
      const keys = itemTitles(item).map(normTitle).filter(Boolean)
      const isbns = itemIsbns(item)
      const hit = keys.map(k => byKey.get(k)).find(Boolean) || isbns.map(i => byIsbn.get(i)).find(Boolean)
      if (hit) {
        if (!hit.cover_url && item.cover_url) hit.cover_url = item.cover_url
        if (item.year && (!hit.year || item.year < hit.year)) hit.year = item.year
        keys.forEach(k => byKey.set(k, hit))
        isbns.forEach(i => byIsbn.set(i, hit))
        hit.aliases = [...new Set([...(hit.aliases || []), ...itemTitles(item)])].filter(t => t !== hit.title)
        hit.isbns = [...new Set([...(hit.isbns || []), ...isbns])]
        continue
      }
      const copy = { ...item }
      out.push(copy)
      keys.forEach(k => byKey.set(k, copy))
      isbns.forEach(i => byIsbn.set(i, copy))
    }
    return out
  }

  const handleAddShell = async (item, authorName) => {
    const title = typeof item === 'string' ? item : item.title
    const isbn = typeof item === 'string' ? null : (item.isbn || null)
    const year = typeof item === 'string' ? null : (item.year || null)
    const cover_url = typeof item === 'string' ? null : (item.cover_url || null)
    const synopsis = typeof item === 'string' ? null : (item.synopsis || null)
    const key = isbn || title
    setCreating(c => ({ ...c, [key]: true }))
    try {
      const { data } = await shellAPI.create(title, authorName, isbn, year, cover_url, synopsis)
      toast.success(`"${title}" añadida`)
      await load()
      navigate(`/book/${data.id}`)
    } catch (err) {
      if (err.response?.status === 400) {
        toast('Este libro ya está en tu biblioteca', { icon: 'ℹ️' })
      } else {
        toast.error(`Error al crear la ficha: ${err.response?.data?.detail || err.message || 'Error desconocido'}`)
      }
    } finally {
      setCreating(c => ({ ...c, [key]: false }))
    }
  }

  if (loading) return (
    <div className="authors-page">
      <div className="page-header"><h1>Autores</h1></div>
      <div className="authors-grid">
        {[...Array(4)].map((_, i) => (
          <div key={i} className="author-card skeleton" style={{ height: 120 }} />
        ))}
      </div>
    </div>
  )

  return (
    <div className="authors-page">
      <div className="page-header">
        <div>
          <h1>Autores</h1>
          <p className="page-sub">
            {authors.length} {authors.length === 1 ? 'autor' : 'autores'} en tu biblioteca
          </p>
        </div>
        <div style={{ display: 'flex', gap: '0.75rem', alignItems: 'center' }}>
          <button
            className="merge-mode-btn"
            onClick={handleDedupAll}
            disabled={deduping}
            style={{ borderColor: '#e74c3c', color: '#e74c3c' }}
            title="Eliminar libros duplicados y unificar autores similares en toda la biblioteca"
          >
            {deduping ? '⏳ Limpiando…' : '🗑 Limpiar duplicados'}
          </button>
          {mergeMode ? (
            <>
              <span style={{ fontSize: '0.85rem', color: 'var(--mist)' }}>
                {mergeSelected.length === 0 ? 'Selecciona dos autores' :
                 mergeSelected.length === 1 ? 'Selecciona un segundo autor' :
                 `${mergeSelected[0].name} + ${mergeSelected[1].name}`}
              </span>
              <button
                className="merge-confirm-btn"
                onClick={handleMergeClick}
                disabled={mergeSelected.length !== 2 || merging}
              >
                🔀 Fusionar
              </button>
              <button className="merge-cancel-btn" onClick={cancelMerge}>Cancelar</button>
            </>
          ) : (
            <button className="merge-mode-btn" onClick={() => setMergeMode(true)}>
              🔀 Fusionar autores
            </button>
          )}
        </div>
      </div>

      {/* Diálogo: elegir cuál es el nombre canónico */}
      {mergeDialog && (
        <div className="merge-overlay" onClick={() => setMergeDialog(null)}>
          <div className="merge-dialog" onClick={e => e.stopPropagation()}>
            <h3>¿Cuál es el nombre correcto?</h3>
            <p style={{ color: 'var(--mist)', fontSize: '0.875rem', marginBottom: '1.25rem' }}>
              El nombre elegido será el que quede. Los libros del otro se moverán a este.
            </p>
            <div className="merge-options">
              <button className="merge-option-btn" onClick={() => handleMergeConfirm(mergeDialog.a, mergeDialog.b)}>
                <strong>{mergeDialog.a.name}</strong>
                <span>{mergeDialog.a.books.length} libro{mergeDialog.a.books.length !== 1 ? 's' : ''} en la app</span>
              </button>
              <button className="merge-option-btn" onClick={() => handleMergeConfirm(mergeDialog.b, mergeDialog.a)}>
                <strong>{mergeDialog.b.name}</strong>
                <span>{mergeDialog.b.books.length} libro{mergeDialog.b.books.length !== 1 ? 's' : ''} en la app</span>
              </button>
            </div>
            <button className="merge-cancel-btn" style={{ marginTop: '1rem' }} onClick={() => setMergeDialog(null)}>
              Cancelar
            </button>
          </div>
        </div>
      )}

      <div className="authors-layout">
        {/* Lista lateral */}
        <div className="authors-list">
          {authors.length === 0 ? (
            <div className="empty-state">
              <User size={40} strokeWidth={1} />
              <p>Añade libros para ver sus autores aquí</p>
            </div>
          ) : (
            authors.map((author, i) => (
              <motion.div
                key={author.name}
                className={`author-item ${
                  mergeMode
                    ? mergeSelected.find(a => a.name === author.name) ? 'merge-selected' : ''
                    : selected?.name === author.name ? 'active' : ''
                }`}
                initial={{ opacity: 0, x: -12 }}
                animate={{ opacity: 1, x: 0 }}
                transition={{ delay: i * 0.05 }}
                onClick={() => mergeMode ? toggleMergeSelect(author) : handleSelectAuthor(author)}
              >
                <div className="author-avatar-sm">
                  {author.name[0].toUpperCase()}
                </div>
                <div className="author-item-info">
                  <span className="author-item-name">{author.name}</span>
                  <span className="author-item-count">
                    {(() => {
                      const booksInApp = author.books.length
                      const booksInBiblio = (author.bibliography || []).filter(item => {
                        const title = typeof item === 'string' ? item : item.title
                        if (!title || title.trim() === '') return false
                        return !isAlreadyInApp(item, author.books)
                      }).length
                      const total = booksInApp + booksInBiblio
                      return `${total} ${total === 1 ? 'libro' : 'libros'}`
                    })()}
                  </span>
                </div>
              </motion.div>
            ))
          )}
        </div>

        {/* Detalle */}
        {selected ? (
          <motion.div
            className="author-detail"
            key={selected.name}
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
          >
            <div className="author-detail-header">
              <div className="author-avatar-lg">
                {selected.name[0].toUpperCase()}
              </div>
              <div style={{flex:1}}>
                <h2>{selected.name}</h2>
              </div>
              <div style={{ display: 'flex', gap: '0.5rem' }}>
                {(() => {
                  const hasAnalyzed = selected.books.some(b => b.phase3_done || b.status === 'complete')
                  return !hasAnalyzed && (
                    <button
                      className="reidentify-author-btn"
                      onClick={() => handleDeleteAuthor(selected.name, hasAnalyzed)}
                      disabled={deletingAuthor}
                      title="Borrar autor y todos sus libros"
                      style={{ border: '1.5px solid #e74c3c', color: '#e74c3c', background: 'transparent' }}
                    >
                      {deletingAuthor ? '⏳' : '🗑 Borrar autor'}
                    </button>
                  )
                })()}
                <button
                  className="reidentify-author-btn"
                  onClick={() => handleReidentifyAuthor(selected.name)}
                  disabled={reidentifying}
                  title="Actualizar bio, bibliografía y crear fichas completas con portada y sinopsis"
                >
                  {reidentifying ? '⏳ Actualizando…' : '↻ Repetir'}
                </button>
              </div>
            </div>

            {selected.bio ? (
              <div className="author-section">
                <h3>Biografía</h3>
                <p>{selected.bio}</p>
              </div>
            ) : (
              <div className="author-section">
                <h3>Biografía</h3>
                <p style={{ color: 'var(--mist)', fontSize: '0.875rem' }}>
                  No hay biografía disponible. Pulsa <strong>↻ Repetir</strong> para buscarla en internet.
                </p>
              </div>
            )}

            {/* Referencias externas del autor */}
            {selected.name && (
              <div className="author-section">
                <h3>Sobre el autor en internet</h3>
                <div className="author-refs-grid">
                  {[
                    { name: 'Wikipedia', icon: '📖', url: `https://es.wikipedia.org/wiki/${encodeURIComponent(selected.name).replace(/%20/g, '_')}` },
                    { name: 'Goodreads', icon: '📚', url: `https://www.goodreads.com/search?q=${encodeURIComponent(selected.name)}&search_type=author` },
                    { name: 'YouTube', icon: '▶️', url: `https://www.youtube.com/results?search_query=${encodeURIComponent(selected.name)}+escritor+entrevista` },
                    { name: 'Twitter/X', icon: '🐦', url: `https://x.com/search?q=${encodeURIComponent(selected.name)}&f=user` },
                    { name: 'Instagram', icon: '📷', url: `https://www.instagram.com/explore/search/keyword/?q=${encodeURIComponent(selected.name)}` },
                    { name: 'Google', icon: '🔍', url: `https://www.google.com/search?q=${encodeURIComponent(selected.name)}+escritor` },
                  ].map(link => (
                    <a key={link.name} href={link.url} target="_blank" rel="noopener noreferrer" className="author-ref-chip">
                      <span>{link.icon}</span>
                      <span>{link.name}</span>
                      <ExternalLink size={11} />
                    </a>
                  ))}
                </div>
              </div>
            )}

            {/* Bibliografía completa estructurada */}
            {(selected.books?.length > 0 || selected.bibliography?.length > 0) && (
              <div className="author-section">
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '1.25rem', flexWrap: 'wrap', gap: '0.5rem' }}>
                  <h3 style={{ margin: 0 }}>Bibliografía</h3>
                  <div className="biblio-filter-tabs">
                    {[['all','Todos'],['analyzed','Analizados'],['unanalyzed','Sin analizar']].map(([val, label]) => (
                      <button
                        key={val}
                        className={`biblio-filter-tab ${biblioFilter === val ? 'active' : ''}`}
                        onClick={() => setBiblioFilter(val)}
                      >{label}</button>
                    ))}
                  </div>
                </div>

                {(() => {
                  const mine = uniqueBooks(selected.books)
                  const done = mine.filter(b => b.status === 'complete' || b.phase3_done).length
                  const fuera = uniqueBiblio(selected.bibliography).filter(i => !isAlreadyInApp(i, mine)).length
                  return (
                    <div className="biblio-summary">
                      <span className="biblio-chip analizado">✓ {done} analizado{done === 1 ? '' : 's'}</span>
                      <span className="biblio-chip biblioteca">● {mine.length - done} en mi biblioteca sin analizar</span>
                      <span className="biblio-chip fuera">○ {fuera} fuera de la biblioteca</span>
                    </div>
                  )
                })()}

                {/* --- SECCIÓN 1: MIS LIBROS (Analizados o en proceso) --- */}
                {uniqueBooks(selected.books).filter(b => {
                  const isAnalyzed = b.status === 'complete' || b.phase3_done
                  if (biblioFilter === 'analyzed') return isAnalyzed
                  if (biblioFilter === 'unanalyzed') return !isAnalyzed
                  return true
                }).length > 0 && (
                  <div className="biblio-subcategory">
                    <h4>Libros en mi biblioteca</h4>
                    <div className="refs-grid">
                      {uniqueBooks(selected.books)
                        .filter(book => {
                          const isAnalyzed = book.status === 'complete' || book.phase3_done
                          if (biblioFilter === 'analyzed') return isAnalyzed
                          if (biblioFilter === 'unanalyzed') return !isAnalyzed
                          return true
                        })
                        .sort((a, b) => (b.year || 0) - (a.year || 0)) // Orden cronológico desc
                        .map(book => {
                          const isAnalyzed = book.status === 'complete' || book.phase3_done
                          const isShell = (book.status === 'shell' || book.status === 'shell_error') && !book.file_path
                          const isProcessing = ['summarizing', 'analyzing_structure', 'identifying', 'structured', 'identified', 'uploading', 'uploaded'].includes(book.status)
                          const canDelete = !isAnalyzed
                          return (
                            <Link
                              key={book.id}
                              to={`/book/${book.id}`}
                              className={`ref-item ${isAnalyzed ? "ref-analizado" : ""}`}
                              style={{ textDecoration: 'none', position: 'relative' }}
                            >
                              <div className="ref-cover">
                                <BookCover
                                  src={coverSrc(book)}
                                  isbn={book.isbn}
                                  title={book.title}
                                  author={selected.name}
                                  alt={book.title}
                                  size={60}
                                />
                              </div>
                              <div className="ref-info">
                                <h4 className="ref-title">{book.title}</h4>
                                {book.year && <span className="ref-year">{book.year}</span>}
                                {isAnalyzed && <span className="status-pill analizado">✓ ANALIZADO</span>}
                                {!isAnalyzed && isProcessing && <span className="status-pill procesando">⏳ EN ANÁLISIS</span>}
                                {!isAnalyzed && !isProcessing && <span className="status-pill sin-analizar">{isShell ? '○ SIN ANALIZAR · solo ficha' : '○ SIN ANALIZAR · sin archivo procesado'}</span>}
                              </div>
                              <div style={{ position: 'absolute', top: '0.5rem', right: '0.5rem', display: 'flex', gap: '4px' }}>
                                <button
                                  className="ref-refresh-btn"
                                  onClick={e => { e.preventDefault(); handleRefreshBook(book.id) }}
                                  disabled={refreshingBook[book.id]}
                                  style={{ background: 'white', border: '1.5px solid #eee', borderRadius: '4px', width: '22px', height: '22px', display: 'flex', alignItems: 'center', justifyContent: 'center', cursor: 'pointer', fontSize: '0.8rem' }}
                                >
                                  {refreshingBook[book.id] ? '⏳' : '↻'}
                                </button>
                                {canDelete && (
                                  <button
                                    onClick={e => { e.preventDefault(); handleDeleteBook(book) }}
                                    disabled={deletingBook[book.id]}
                                    style={{ background: 'white', border: '1.5px solid #ffeded', borderRadius: '4px', width: '22px', height: '22px', display: 'flex', alignItems: 'center', justifyContent: 'center', cursor: 'pointer', fontSize: '0.8rem', color: '#e74c3c' }}
                                  >
                                    {deletingBook[book.id] ? '⏳' : '×'}
                                  </button>
                                )}
                              </div>
                            </Link>
                          )
                        })}
                    </div>
                  </div>
                )}

                {/* --- SECCIÓN 2: OTRAS OBRAS (Bibliografía externa) --- */}
                {biblioFilter !== 'analyzed' && (() => {
                  const otras = uniqueBiblio(selected.bibliography)
                    .filter(item => !isAlreadyInApp(item, selected.books))
                    .sort((a, b) => (b.year || 0) - (a.year || 0)) // Orden cronológico desc
                  const propias = otras.filter(i => !i.foreign)
                  const extranjeras = otras.filter(i => i.foreign)
                  const IDIOMAS = { fin: 'finés', fre: 'francés', fra: 'francés', eng: 'inglés', ger: 'alemán', deu: 'alemán', ita: 'italiano', por: 'portugués', dut: 'neerlandés', nld: 'neerlandés', swe: 'sueco', nor: 'noruego', dan: 'danés', pol: 'polaco', rus: 'ruso', tur: 'turco', heb: 'hebreo', gre: 'griego', ell: 'griego', cze: 'checo', ces: 'checo', hun: 'húngaro', rum: 'rumano', ron: 'rumano', jpn: 'japonés', kor: 'coreano', chi: 'chino', zho: 'chino' }
                  const card = (item, i) => {
                    const { title, isbn, year, cover_url } = item
                    const key = isbn || title
                    const isCreating = creating[key]
                    return (
                      <div key={i} className="ref-item" style={{ position: 'relative', opacity: 0.85, background: 'rgba(255,255,255,0.4)' }}>
                        <div className="ref-cover">
                          <BookCover src={cover_url || null} isbn={isbn} title={title} author={selected.name} alt={title} size={60} />
                        </div>
                        <div className="ref-info">
                          <h4 className="ref-title">{title}</h4>
                          {year && <span className="ref-year">{year}</span>}
                          {item.foreign
                            ? <span className="status-pill fuera">Edición en {IDIOMAS[item.edlang] || item.edlang || 'otro idioma'}</span>
                            : <span className="status-pill fuera">○ NO ANALIZADO · fuera de la biblioteca</span>}
                        </div>
                        <button
                          className="ref-add-btn"
                          onClick={() => handleAddShell(item, selected.name)}
                          disabled={isCreating}
                          title="Añadir a mi biblioteca"
                          style={{
                            position: 'absolute', top: '0.5rem', right: '0.5rem', background: 'var(--gold)', border: 'none',
                            borderRadius: '50%', width: '26px', height: '26px', display: 'flex', alignItems: 'center',
                            justifyContent: 'center', cursor: 'pointer', color: 'var(--ink)', boxShadow: '0 2px 6px rgba(0,0,0,0.1)'
                          }}
                        >
                          {isCreating ? '…' : <Plus size={15} />}
                        </button>
                      </div>
                    )
                  }
                  if (!otras.length) return null
                  return (
                    <>
                      {propias.length > 0 && (
                        <div className="biblio-subcategory" style={{ marginTop: '2.5rem' }}>
                          <h4>Otras obras del autor</h4>
                          <div className="refs-grid">{propias.map(card)}</div>
                        </div>
                      )}
                      {extranjeras.length > 0 && (
                        <details className="biblio-subcategory" style={{ marginTop: '2rem' }}>
                          <summary style={{ cursor: 'pointer', fontWeight: 600 }}>
                            Ediciones en otros idiomas ({extranjeras.length})
                          </summary>
                          <p style={{ fontSize: '0.8rem', color: 'var(--mist)', margin: '0.5rem 0 1rem' }}>
                            Traducciones de obras del autor a otros idiomas, con el título de esa edición. Normalmente son una obra que ya conoces.
                          </p>
                          <div className="refs-grid">{extranjeras.map(card)}</div>
                        </details>
                      )}
                    </>
                  )
                })()}
              </div>
            )}
          </motion.div>
        ) : (
          <div className="author-placeholder">
            <User size={48} strokeWidth={1} />
            <p>Selecciona un autor para ver su bibliografía</p>
          </div>
        )}
      </div>
    </div>
  )
}
