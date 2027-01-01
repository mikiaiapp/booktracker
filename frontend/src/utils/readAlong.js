// Punto de lectura: posición aproximada (fracción 0-1) de lo que suena, para marcarla en el texto.
// Es un almacén mínimo fuera de React: solo se vuelven a pintar los textos marcables, no la página entera.
import { useSyncExternalStore } from 'react'

let state = { type: null, chapterId: null, characterId: null, fraction: null }
const subs = new Set()

export function setReadProgress(next) {
  const f = next.fraction
  const same = state.type === next.type && String(state.chapterId) === String(next.chapterId)
    && String(state.characterId) === String(next.characterId)
  if (same && f != null && state.fraction != null && Math.abs(f - state.fraction) < 0.002) return
  if (same && f == null && state.fraction == null) return
  state = { type: next.type ?? null, chapterId: next.chapterId ?? null, characterId: next.characterId ?? null, fraction: f ?? null }
  subs.forEach(fn => fn())
}

export const clearReadProgress = () => setReadProgress({ type: null, fraction: null })

const subscribe = (fn) => { subs.add(fn); return () => subs.delete(fn) }
const snapshot = () => state
export const useReadProgress = () => useSyncExternalStore(subscribe, snapshot)

// Texto que se lee en voz alta para un capítulo (tiene que coincidir con el del servidor: título. resumen. Eventos clave: …)
export function chapterSpoken(ch) {
  let events = ch.key_events
  if (typeof events === 'string') { try { events = JSON.parse(events) } catch { events = [] } }
  events = Array.isArray(events) ? events.map(String).filter(Boolean) : []
  const head = `${ch.title}. `
  const summary = ch.summary || ''
  let total = head.length + summary.length
  const evStart = []
  if (events.length) {
    let pos = total + '. Eventos clave: '.length
    events.forEach(e => { evStart.push(pos); pos += e.length + 2 })
    total = pos - 2
  }
  return { total: Math.max(total, 1), summaryStart: head.length, events, evStart }
}
