import React, { useEffect, useState, useCallback, useMemo } from 'react'
import { Link, useNavigate, useLocation } from 'react-router-dom'
import { motion, AnimatePresence } from 'framer-motion'
import toast from 'react-hot-toast'
import { authorsAPI, shellAPI, booksAPI, taskAPI, analysisAPI } from '../utils/api'
import { BookOpen, User, ExternalLink, Plus, ArrowLeft } from 'lucide-react'
import BookCover, { coverSrc } from '../components/BookCover'
import './AuthorsPage.css'

// Lo último cargado: al volver a Autores se ve al momento mientras se refresca
let cacheAutores = null
const cacheTitulos = new Map()
const cacheObras = new WeakMap()

export default function AuthorsPage() {
  const [authors, setAuthors] = useState(() => cacheAutores || [])
  const [loading, setLoading] = useState(!cacheAutores)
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
      cacheAutores = r.data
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

  // Completa en segundo plano fotos, carátulas, sinopsis y años que falten (el servidor limita a una pasada por hora) y
  // refresca la lista de vez en cuando para que se vea lo que va apareciendo
  useEffect(() => {
    analysisAPI.fillYears().catch(() => {})
    const t = [20000, 60000, 150000, 300000].map(ms => setTimeout(() => {
      authorsAPI.list().then(r => {
        if (JSON.stringify(r.data) === JSON.stringify(cacheAutores)) return   // sin cambios: no recalcular
        cacheAutores = r.data
        setAuthors(r.data)
        const cur = selectedRef.current
        if (cur) { const u = r.data.find(a => a.name === cur.name); if (u) setSelected(u) }
      }).catch(() => {})
    }, ms))
    return () => t.forEach(clearTimeout)
  }, [])

  useEffect(() => {
    authorsAPI.list().then(r => {
      cacheAutores = r.data
      setAuthors(r.data)
      setLoading(false)
      // Volver al mismo autor y a la misma pestaña (Todos / Analizados / No analizados) al regresar de un libro:
      // lo dice el estado de la navegación y, si no, lo último que se vio en esta sesión
      let guardado = {}
      try { guardado = JSON.parse(sessionStorage.getItem('authors_nav') || '{}') } catch { /* sin sesión */ }
      const targetAuthor = location.state?.author || guardado.author
      if (targetAuthor) {
        const found = r.data.find(a => a.name === targetAuthor)
        if (found) setSelected(found)
      }
      const f = location.state?.filter || guardado.filter
      if (['all', 'analyzed', 'unanalyzed'].includes(f)) setBiblioFilter(f)
    }).catch(() => setLoading(false))
  }, [])

  // Al seleccionar un autor, crea automáticamente fichas para todos los libros
  // de su bibliografía que aún no estén en la app
  const handleSelectAuthor = (author) => {
    setSelected(author)
    if (window.innerWidth <= 700) window.scrollTo(0, 0)
  }

  // Vuelve a la lista dejando a la vista el autor que estaba abierto
  const volverALista = () => {
    const nombre = selected?.name
    setSelected(null)
    setTimeout(() => document.querySelector(`[data-autor="${CSS.escape(nombre || '')}"]`)?.scrollIntoView({ block: 'center' }), 0)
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
  // Recuerda autor y pestaña: al volver atrás desde un libro se sigue en la parte del autor
  useEffect(() => {
    try { sessionStorage.setItem('authors_nav', JSON.stringify({ author: selected?.name || null, filter: biblioFilter })) } catch { /* sin sesión */ }
  }, [selected, biblioFilter])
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
    let v = cacheTitulos.get(t)
    if (v === undefined) cacheTitulos.set(t, v = claveTitulo(t))
    return v
  }
  const claveTitulo = (t) => {
    let s = t.toLowerCase().trim()
    s = s.split(' / ')[0].replace(/\s[-–—]\s.*$/, '')
    s = s.replace(/\([^)]*\)|\[[^\]]*\]/g, ' ')
    s = s.replace(/\bt\s*\/\s*d\b/g, ' ')                                                    // «T/D» (tapa dura)
    s = s.replace(/^(.*?),\s*(el|la|los|las|un|una|the|le|les|il|l'|der|die|das)\s*$/, '$2 $1')  // «Laberinto de los espíritus, El»
    s = s.replace(/\b(with bonus material|nueva|nuevo|segunda|tercera|primera|edici[oó]n|ilustrad[ao]|bolsillo|especial|aniversario|revisad[ao]|ampliad[ao]|definitiv[ao]|edition|pocket)\b.*$/i, '')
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
    if (a === b) return 0
    if (Math.abs(m - n) > 0.3 * Math.max(m, n)) return 1   // ningún umbral pasa de 0,3: no hace falta calcularla
    // Solo la franja central de la matriz: fuera de ella la distancia ya supera el umbral
    const tope = Math.floor(0.3 * Math.max(m, n))
    let prev = new Int32Array(n + 1), cur = new Int32Array(n + 1)
    for (let j = 0; j <= n; j++) prev[j] = j <= tope ? j : tope + 1
    for (let i = 1; i <= m; i++) {
      const desde = Math.max(1, i - tope), hasta = Math.min(n, i + tope), ca = a.charCodeAt(i - 1)
      cur[desde - 1] = desde === 1 && i <= tope ? i : tope + 1
      let min = cur[desde - 1]
      for (let j = desde; j <= hasta; j++) {
        let v = prev[j - 1] + (ca === b.charCodeAt(j - 1) ? 0 : 1)
        if (prev[j] + 1 < v) v = prev[j] + 1
        if (cur[j - 1] + 1 < v) v = cur[j - 1] + 1
        cur[j] = v
        if (v < min) min = v
      }
      if (hasta < n) cur[hasta + 1] = tope + 1
      if (min > tope) return 1
      const t = prev; prev = cur; cur = t
    }
    return prev[n] > tope ? 1 : prev[n] / Math.max(m, n)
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

  // Antologías, adaptaciones, guías, homenajes… que figuran bajo el nombre del autor pero no son obras suyas
  const NO_ES_OBRA = /antolog|\blos mejores (cuentos|relatos)|\bobras? (completas|escogidas|selectas)|\b(cuentos|relatos) (completos|escogidos|selectos)|maestros de la prosa|novelistas imprescindibles|traducid[oa] y adaptad|\badaptad[oa]\b|edici[oó]n (adaptada|escolar|biling[uü]e)|\b(en )?c[oó]mic\b|graphic novel|audio ?(libro|book)|study guide|gu[ií]a de (estudio|lectura)|cuaderno de|^(resumen|summary|an[aá]lisis|analysis|gu[ií]a|guide) (de|of)\b|\bbox(ed)? ?set\b|\bcomplete works\b|\bbooks? collection\b|\bcollection set\b|\bseries \d+ books\b|\bestoig\b|\bestuche\b|\s\+\s|\btrilog|\btetralog|travel journal|diario de viaje|elokuvana|matkap/i
  // Respuestas de la IA o de un catálogo coladas como si fueran títulos, y packs (espejo del backend)
  const BASURA = /^el t[ií]tulo (oficial|en castellano|original|es\b)|no tiene (una )?traducci|^no (hay|existe) una traducci|^sin traducir\.?$|^lo lamento|no est[aá] disponible en espa|\b\d[ -]?books?\b|\b2-in-1\b|\bdumpbin\b|three complete novels|megapack/i
  const noEsObra = (title, authorName) => {
    const t = title || ''
    if (BASURA.test(t)) return true
    if (NO_ES_OBRA.test(t) || NO_ES_OBRA.test(t.normalize('NFD').replace(/[\u0300-\u036f]/g, ''))) return true
    const a = (authorName || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim()
    return a.length >= 6 && t.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().includes(a)
  }

  // Idioma de una edición por el grupo del ISBN (978-88 = italiano, 978-2 = francés…). «es» = español (no se considera extranjera);
  // undefined = no se sabe. Sirve para separar las ediciones en otros idiomas aunque aún no se haya consultado su idioma real.
  const ISBN_ES = ['84', '950', '956', '958', '968', '970', '980', '987', '607', '612', '9972', '9974', '9977', '9978']
  const ISBN_IDIOMA = { '0': 'inglés', '1': 'inglés', '2': 'francés', '3': 'alemán', '4': 'japonés', '5': 'ruso', '7': 'chino', '80': 'checo', '82': 'noruego', '83': 'polaco', '85': 'portugués', '86': 'serbio', '87': 'danés', '88': 'italiano', '89': 'coreano', '90': 'neerlandés', '91': 'sueco', '94': 'neerlandés', '951': 'finés', '952': 'finés', '953': 'croata', '954': 'búlgaro', '957': 'chino', '960': 'griego', '961': 'esloveno', '963': 'húngaro', '964': 'persa', '965': 'hebreo', '966': 'ucraniano', '972': 'portugués', '973': 'rumano', '974': 'tailandés', '975': 'turco', '986': 'chino', '989': 'portugués', '604': 'vietnamita', '605': 'turco', '606': 'rumano' }
  const isbnIdioma = (isbn) => {
    const d = isbn13(isbn)
    if (!d) return undefined
    let g = ''
    if (d.startsWith('978')) g = d.slice(3)
    else if (d.startsWith('9791')) return d[4] === '0' ? 'francés' : d[4] === '1' ? 'coreano' : d[4] === '2' ? 'italiano' : undefined
    else if (d.startsWith('9798')) return 'inglés'
    else return undefined
    for (const len of [4, 3, 2, 1]) {
      const p = g.slice(0, len)
      if (ISBN_ES.includes(p)) return 'es'
      if (ISBN_IDIOMA[p]) return ISBN_IDIOMA[p]
    }
    return undefined
  }

  // Bibliografía sin duplicados (también la ya guardada antes): una entrada por obra. Une por título, por ISBN y por parecido de
  // título (misma obra en catalán/italiano/español o con subtítulo), sin unir nunca volúmenes con números distintos.
  const uniqueBiblio = (list, authorName) => {
    const out = []
    const byKey = new Map()
    const byIsbn = new Map()
    const cifras = new Map()
    const numerosDe = (t) => { let v = cifras.get(t); if (v === undefined) cifras.set(t, v = (t.match(/\d+/g) || []).join(',')); return v }
    const mismosNumeros = (a, b) => numerosDe(a) === numerosDe(b)
    // Título en crudo (con puntuación), sin tildes ni artículo inicial, para reconocer «Título: subtítulo», «¡Título! subtítulo» o «Título/ traducción»
    const memo = (f) => { const m = new Map(); return (t) => { let v = m.get(t); if (v === undefined) m.set(t, v = f(t)); return v } }
    const crudo = memo((t) => (t || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '')
      .replace(/^[^a-z0-9]*(el|la|los|las|un|una|the|le|les|il|l|der|die|das)\s+/, ''))
    const baseClave = memo((t) => normTitle(crudo(t).split(/\s*(?::|!|\?|\/|\s-\s|\s–\s|\.\s)\s*/)[0]))
    const patron = memo((corto) => {
      const ws = normTitle(corto).split(' ').filter(Boolean)
      return ws.length < 3 ? null : new RegExp('^[^a-z0-9]*' + ws.join('[^a-z0-9]+') + '\\s*[:!?/\\-–—.]')
    })
    const esSubtituloDe = (corto, largo) => patron(corto)?.test(crudo(largo)) || false
    const parecido = (item, k) => {
      if (k.length < 6) return null
      for (const ex of out) {
        const k2 = normTitle(ex.title)
        if (k2.length < 6) continue
        // Títulos cortos (6-9 letras): solo si son casi idénticos y las fechas no se contradicen
        if ((k.length < 10 || k2.length < 10) && mismosNumeros(k, k2) && editDist(k, k2) <= 0.2 &&
            !(item.year && ex.year && item.year !== ex.year)) return ex
        if (k.length < 10 || k2.length < 10) continue
        // 1) casi idénticos (misma obra en catalán/italiano/español…), sin unir nunca volúmenes con números distintos
        if (mismosNumeros(k, k2) && editDist(k, k2) <= 0.15) return ex
        // 2) uno es el título y el otro ese mismo título con subtítulo o traducción detrás
        const [corto, largo] = k.length <= k2.length ? [item.title, ex.title] : [ex.title, item.title]
        if (esSubtituloDe(corto, largo)) return ex
        // 3) misma base de título (3+ palabras) y la misma carátula: dos ediciones del mismo libro con subtítulos distintos
        const bk = baseClave(item.title)
        const bk2 = baseClave(ex.title)
        if (bk.split(' ').length >= 3 && bk === bk2 && item.cover_url && item.cover_url === ex.cover_url) return ex
        // 4) misma fecha de publicación y título casi igual (variantes de ortografía: Trágate / Tráguese / Trague ese sapo): es el mismo libro
        //    Si a alguno le falta la fecha (aún no se ha buscado), se exige un parecido mayor
        if (bk.length >= 8 && bk2.length >= 8 && mismosNumeros(bk, bk2)) {
          const d = editDist(bk, bk2)
          if (item.year && ex.year && item.year === ex.year && d <= 0.3) return ex
          if ((!item.year || !ex.year) && d <= 0.2) return ex
        }
        // 5) misma fecha y la misma carátula: es el mismo libro aunque el título venga distinto (traducciones, subtítulos)
        if (item.year && ex.year && item.year === ex.year && item.cover_url && item.cover_url === ex.cover_url) return ex
      }
      return null
    }
    for (const raw of list || []) {
      const item = typeof raw === 'string' ? { title: raw } : raw
      if (!item?.title || !item.title.trim() || item.title.length > 110 || noEsObra(item.title, authorName)) continue   // vacío, una frase, o una antología/guía
      const keys = itemTitles(item).map(normTitle).filter(Boolean)
      const isbns = itemIsbns(item)
      // Todas las entradas ya vistas que comparten algún título, alias o ISBN con esta: se unen en una (fusión transitiva)
      const previos = [...new Set([...keys.map(k => byKey.get(k)), ...isbns.map(i => byIsbn.get(i))].filter(Boolean))]
      let hit = previos[0] || (keys[0] ? parecido(item, keys[0]) : null)
      for (const otro of previos.slice(1)) {
        if (otro === hit) continue
        hit.aliases = [...new Set([...(hit.aliases || []), otro.title, ...(otro.aliases || [])])].filter(t => t !== hit.title)
        hit.isbns = [...new Set([...(hit.isbns || []), ...(otro.isbns || []), ...itemIsbns(otro)])]
        if (!hit.cover_url && otro.cover_url) hit.cover_url = otro.cover_url
        if (!hit.synopsis && otro.synopsis) hit.synopsis = otro.synopsis
        if (!hit.libro && otro.libro) hit.libro = otro.libro
        if (otro.year && (!hit.year || otro.year < hit.year)) hit.year = otro.year
        hit.foreign = Boolean(hit.foreign && otro.foreign)
        out.splice(out.indexOf(otro), 1)
        itemTitles(otro).map(normTitle).filter(Boolean).forEach(k => byKey.set(k, hit))
        itemIsbns(otro).forEach(i => byIsbn.set(i, hit))
      }
      if (hit) {
        hit.foreign = Boolean(hit.foreign && (item.foreign ?? (isbnIdioma(item.isbn) && isbnIdioma(item.isbn) !== 'es')))
        if (!hit.cover_url && item.cover_url) hit.cover_url = item.cover_url
        if (item.year && (!hit.year || item.year < hit.year)) hit.year = item.year
        keys.forEach(k => byKey.set(k, hit))
        isbns.forEach(i => byIsbn.set(i, hit))
        hit.aliases = [...new Set([...(hit.aliases || []), ...itemTitles(item)])].filter(t => t !== hit.title)
        hit.isbns = [...new Set([...(hit.isbns || []), ...isbns])]
        continue
      }
      const copy = { ...item }
      if (copy.foreign && IDIOMAS_PROPIOS.includes(String(copy.edlang || '').toLowerCase())) copy.foreign = false
      // Edición en otro idioma: solo si lo dice el servidor (idioma real de la edición). El grupo del ISBN NO basta: un título en
      // español con ISBN extranjero suele ser la propia obra (su única edición conocida) y ocultarla dejaba la bibliografía corta
      out.push(copy)
      keys.forEach(k => byKey.set(k, copy))
      isbns.forEach(i => byIsbn.set(i, copy))
    }
    return out
  }

  // Idiomas que no cuentan como «otro idioma»: español, catalán, gallego, euskera e inglés (muchos autores escriben en inglés y su
  // edición original lo es)
  const IDIOMAS_PROPIOS = ['es', 'spa', 'ca', 'cat', 'gl', 'glg', 'eu', 'eus', 'en', 'eng']

  // UNA sola cuenta de las obras de un autor, para la lista lateral y para su ficha: analizados, no analizados (fichas de la
  // biblioteca + obras del autor que no tienes, sin repetir y sin antologías) y aparte las ediciones en otros idiomas y modernas
  const buildObras = (author) => {
    const mine = uniqueBooks(author.books)
    const esAnalizado = (b) => b.status === 'complete' || b.phase3_done
    const analizados = mine.filter(esAnalizado).sort((a, b) => (b.year || 0) - (a.year || 0))
    // Grupos de títulos que son la misma obra (original + traducciones), tal como los dejó la limpieza de la bibliografía
    const grupos = (author.bibliography || []).map(it => new Set(itemTitles(it).map(normTitle).filter(Boolean)))
    const mismaObra = (t1, t2) => { const a = normTitle(t1), b = normTitle(t2); return a === b || grupos.some(g => g.has(a) && g.has(b)) }
    // Entradas que la limpieza marcó como «no es obra suya» (antologías, de otro autor…): van al desplegable, no cuentan
    const buenas = (author.bibliography || []).filter(i => !i.descartada)
    const malas = (author.bibliography || []).filter(i => i.descartada)
    const clavesMalas = new Set(malas.flatMap(itemTitles).map(normTitle))
    buenas.flatMap(itemTitles).forEach(t => clavesMalas.delete(normTitle(t)))
    const todasLasFichas = mine.filter(b => !esAnalizado(b) && !noEsObra(b.title, author.name) &&
      !analizados.some(a => mismaObra(a.title, b.title))).map(b => {
      const lang = (b.language || '').toLowerCase()
      const propio = !lang || IDIOMAS_PROPIOS.includes(lang)        // idioma desconocido: no se esconde
      return {
        title: b.title, year: b.year, isbn: b.isbn, cover_url: coverSrc(b) || b.cover_url,
        synopsis: b.synopsis, libro: b, ...(propio ? {} : { foreign: true, edlang: lang }),
      }
    })
    const fichas = todasLasFichas.filter(f => !clavesMalas.has(normTitle(f.title)))
    const fichasMalas = todasLasFichas.filter(f => clavesMalas.has(normTitle(f.title)))
    const otras = uniqueBiblio([...fichasMalas, ...malas], author.name).filter(i => !isAlreadyInApp(i, analizados))
      .map(i => ({ ...i, descartada: true }))
    // Las entradas de la bibliografía solo se descartan si son un libro YA ANALIZADO; las que coinciden con una ficha se unen a ella
    // (así sus alias enlazan fichas que son la misma obra en otro idioma)
    const externas = uniqueBiblio(buenas, author.name).filter(i => !isAlreadyInApp(i, analizados))
    const todasNo = uniqueBiblio([...fichas, ...externas], author.name).map(it => {
      const f = fichas.find(x => normTitle(x.title) === normTitle(it.title))
      return f ? { ...it, libro: f.libro } : it
    }).sort((a, b) => (b.year || 0) - (a.year || 0))
    // Ediciones modernas de un autor ya fallecido (año de la edición muy posterior a su muerte): reediciones, antologías
    const muerte = parseInt(((author.years || '').split('-')[1]) || '') || null
    const marcadas = todasNo.map(i => (muerte && i.year && i.year > muerte + 2 && !i.libro) ? { ...i, moderna: true } : i)
    return {
      mine, analizados, todasNo,
      noAnalizados: marcadas.filter(i => !i.foreign && !i.moderna),
      extranjeras: [...marcadas.filter(i => i.foreign || i.moderna), ...otras],
    }
  }

  // ── Buscador y filtros de la lista de autores ──
  const [consulta, setConsulta] = useState('')
  const [letra, setLetra] = useState(null)          // inicial del apellido
  const [estadoAutor, setEstadoAutor] = useState('todos')   // 'todos' | 'analizados' | 'sin'
  const sinTildes = (t) => (t || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase()
  const apellidoDe = (name) => (name || '').trim().split(/\s+/).slice(-1)[0] || ''
  const inicialDe = (name) => {
    const c = sinTildes(apellidoDe(name)).replace(/[^a-z]/g, '')[0]
    return c ? c.toUpperCase() : '#'
  }
  // Obras de cada autor (una sola vez por cambio de datos): recuento de la lista y filtro «con analizados»
  const obrasPor = useMemo(() => Object.fromEntries((authors || []).map(a => {
    if (!cacheObras.has(a)) cacheObras.set(a, buildObras(a))
    return [a.name, cacheObras.get(a)]
  })), [authors])
  // Autores que cumplen la búsqueda y el estado (sin la letra: así las letras se atenúan según lo que queda)
  const candidatos = useMemo(() => {
    const q = sinTildes(consulta).trim().split(/\s+/).filter(Boolean)
    return (authors || []).filter(a => {
      const n = sinTildes(a.name)
      if (q.length && !q.every(w => n.includes(w))) return false      // todas las palabras, en cualquier orden (nombre o apellido)
      const o = obrasPor[a.name]
      if (estadoAutor === 'analizados' && !(o?.analizados.length > 0)) return false
      if (estadoAutor === 'sin' && (o?.analizados.length > 0)) return false
      return true
    })
  }, [authors, consulta, estadoAutor, obrasPor])
  const letrasConAutor = useMemo(() => new Set(candidatos.map(a => inicialDe(a.name))), [candidatos])
  // Orden alfabético por apellido (como en una biblioteca)
  const visibles = useMemo(() => candidatos
    .filter(a => !letra || inicialDe(a.name) === letra)
    .sort((a, b) => sinTildes(apellidoDe(a.name)).localeCompare(sinTildes(apellidoDe(b.name))) || sinTildes(a.name).localeCompare(sinTildes(b.name))),
  [candidatos, letra])
  const hayFiltros = Boolean(consulta.trim() || letra || estadoAutor !== 'todos')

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
    <div className={`authors-page ${selected ? 'con-detalle' : ''}`}>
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

      {/* Buscador y filtros */}
      <div className="authors-toolbar">
        <input
          type="search"
          className="authors-search"
          placeholder="Buscar autor por nombre o apellido…"
          value={consulta}
          onChange={e => setConsulta(e.target.value)}
        />
        <div className="authors-chips">
          {[['todos', 'Todos'], ['analizados', 'Con analizados'], ['sin', 'Sin analizar']].map(([v, l]) => (
            <button key={v} className={`authors-chip ${estadoAutor === v ? 'active' : ''}`} onClick={() => setEstadoAutor(v)}>{l}</button>
          ))}
        </div>
        <div className="authors-letters" role="group" aria-label="Filtrar por inicial del apellido">
          {'ABCDEFGHIJKLMNOPQRSTUVWXYZ#'.split('').map(l => (
            <button
              key={l}
              className={`authors-letter ${letra === l ? 'active' : ''}`}
              disabled={!letrasConAutor.has(l)}
              onClick={() => setLetra(letra === l ? null : l)}
            >{l}</button>
          ))}
        </div>
        <div className="authors-count">
          {visibles.length} de {authors.length} autores
          {hayFiltros && <button className="authors-clear" onClick={() => { setConsulta(''); setLetra(null); setEstadoAutor('todos') }}>Quitar filtros</button>}
        </div>
      </div>

      <div className="authors-layout">
        {/* Lista lateral */}
        <div className={`authors-list ${!selected ? 'sin-seleccion' : ''}`}>
          {authors.length === 0 ? (
            <div className="empty-state">
              <User size={40} strokeWidth={1} />
              <p>Añade libros para ver sus autores aquí</p>
            </div>
          ) : (
            visibles.length === 0 ? (
              <div className="empty-state" style={{ gridColumn: '1 / -1' }}>
                <User size={40} strokeWidth={1} />
                <p>Ningún autor coincide con la búsqueda</p>
              </div>
            ) : visibles.map((author, i) => (
              <motion.div
                key={author.name}
                data-autor={author.name}
                className={`author-item ${
                  mergeMode
                    ? mergeSelected.find(a => a.name === author.name) ? 'merge-selected' : ''
                    : selected?.name === author.name ? 'active' : ''
                }`}
                initial={{ opacity: 0, x: -12 }}
                animate={{ opacity: 1, x: 0 }}
                transition={{ delay: Math.min(i, 8) * 0.03 }}
                onClick={() => mergeMode ? toggleMergeSelect(author) : handleSelectAuthor(author)}
              >
                <div className="author-avatar-sm" style={author.photo ? { backgroundImage: `url(${author.photo})`, backgroundSize: 'cover', backgroundPosition: 'center top', color: 'transparent' } : undefined}>
                  {author.name[0].toUpperCase()}
                </div>
                <div className="author-item-info">
                  <span className="author-item-name">{author.name}</span>
                  <span className="author-item-count">
                    {(() => {
                      // Mismo recuento que la ficha del autor: analizados + no analizados (sin ediciones extranjeras ni antologías)
                      const o = obrasPor[author.name] || buildObras(author)
                      const total = o.analizados.length + o.noAnalizados.length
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
            {/* Móvil: cabecera fija con el botón de volver y el autor, siempre a mano al desplazarse por su ficha */}
            <div className="author-sticky-bar">
              <button className="author-back-btn" onClick={volverALista}>
                <ArrowLeft size={16} /> Autores
              </button>
              <span className="author-sticky-name">{selected.name}</span>
            </div>
            <div className="author-detail-header">
              <div className="author-avatar-lg" style={selected.photo ? { backgroundImage: `url(${selected.photo})`, backgroundSize: 'cover', backgroundPosition: 'center top', color: 'transparent' } : undefined}>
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
                <div className="author-bio-row">
                  <p>{selected.bio}</p>
                </div>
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
                    {[['all','Todos'],['analyzed','Analizados'],['unanalyzed','No analizados']].map(([val, label]) => (
                      <button
                        key={val}
                        className={`biblio-filter-tab ${biblioFilter === val ? 'active' : ''}`}
                        onClick={() => setBiblioFilter(val)}
                      >{label}</button>
                    ))}
                  </div>
                </div>

                {(() => {
                  const IDIOMAS = { fin: 'finés', fr: 'francés', it: 'italiano', de: 'alemán', pt: 'portugués', nl: 'neerlandés', ru: 'ruso', sv: 'sueco', pl: 'polaco', fre: 'francés', fra: 'francés', eng: 'inglés', ger: 'alemán', deu: 'alemán', ita: 'italiano', por: 'portugués', dut: 'neerlandés', nld: 'neerlandés', swe: 'sueco', nor: 'noruego', dan: 'danés', pol: 'polaco', rus: 'ruso', tur: 'turco', heb: 'hebreo', gre: 'griego', ell: 'griego', cze: 'checo', ces: 'checo', hun: 'húngaro', rum: 'rumano', ron: 'rumano', jpn: 'japonés', kor: 'coreano', chi: 'chino', zho: 'chino' }
                  const { analizados, noAnalizados, extranjeras, todasNo } = obrasPor[selected.name] || buildObras(selected)

                  const tarjeta = (item, i) => {
                    const key = item.isbn || item.title
                    const isCreating = creating[key]
                    const contenido = (
                      <>
                        <div className="ref-cover">
                          <BookCover src={item.cover_url || null} isbn={item.isbn} title={item.title} author={selected.name} alt={item.title} size={60} />
                        </div>
                        <div className="ref-info">
                          <h4 className="ref-title">{item.title}</h4>
                          {item.year && <span className="ref-year">{item.year}</span>}
                          {item.analizado
                            ? <span className="status-pill analizado">✓ ANALIZADO</span>
                            : <span className="status-pill fuera">○ NO ANALIZADO</span>}
                          {item.foreign && <span className="status-pill fuera">Edición en {IDIOMAS[item.edlang] || item.edlang || 'otro idioma'}</span>}
                          {item.descartada && <span className="status-pill fuera">Antología, pack u obra ajena</span>}
                          {!item.foreign && item.moderna && <span className="status-pill fuera">Edición moderna / antología</span>}
                          {item.synopsis && <p className="ref-synopsis">{item.synopsis}</p>}
                        </div>
                      </>
                    )
                    return item.libro ? (
                      <Link key={i} to={`/book/${item.libro.id}`} state={{ from: 'authors', author: selected.name, filter: biblioFilter }} className={`ref-item ${item.analizado ? 'ref-analizado' : ''}`} style={{ textDecoration: 'none', position: 'relative' }}>
                        {contenido}
                      </Link>
                    ) : (
                      <div key={i} className="ref-item" style={{ position: 'relative' }}>
                        {contenido}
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

                  return (
                    <>
                      <div className="biblio-summary">
                        <span className="biblio-chip analizado">✓ {analizados.length} analizado{analizados.length === 1 ? '' : 's'}</span>
                        <span className="biblio-chip fuera">○ {noAnalizados.length} no analizado{noAnalizados.length === 1 ? '' : 's'}</span>
                      </div>

                      {(() => {
                        // UNA sola lista, del más moderno al más antiguo; cada libro dice si está analizado o no
                        const deLibro = (book) => ({
                          title: book.title, year: book.year, isbn: book.isbn, cover_url: coverSrc(book) || book.cover_url,
                          synopsis: book.synopsis, libro: book, analizado: true,
                        })
                        const lista = [...analizados.map(deLibro), ...noAnalizados]
                          .filter(i => biblioFilter === 'all' || (biblioFilter === 'analyzed' ? i.analizado : !i.analizado))
                          .sort((x, y) => (y.year || 0) - (x.year || 0))
                        return lista.length > 0 && <div className="refs-grid">{lista.map(tarjeta)}</div>
                      })()}
                      {biblioFilter !== 'analyzed' && extranjeras.length > 0 && (
                        <details style={{ marginTop: '1.5rem' }}>
                          <summary style={{ cursor: 'pointer', fontWeight: 600 }}>Otros idiomas, ediciones modernas y antologías ({extranjeras.length})</summary>
                          <div className="refs-grid" style={{ marginTop: '0.75rem' }}>{extranjeras.map(tarjeta)}</div>
                        </details>
                      )}
                    </>
                  )
                })()}
              </div>
            )}

            <button className="author-back-btn author-back-bottom" onClick={volverALista}>
              <ArrowLeft size={16} /> Volver a Autores
            </button>
          </motion.div>
        ) : null}
      </div>
    </div>
  )
}
