// ¿Qué libro está sonando ahora? (lecturas o podcast). Devuelve el id del libro o null.
import { useSyncExternalStore } from 'react'
import { hostAudio } from './audioHost'

const RE = /\/analysis\/([^/]+)\/(?:tts\/audio|podcast\/audio)/

function compute() {
  for (const kind of ['tts', 'podcast']) {
    const el = hostAudio(kind)
    if (el.src && !el.paused && !el.ended) {
      const m = RE.exec(el.src)
      if (m) return decodeURIComponent(m[1])
    }
  }
  return null
}

function subscribe(fn) {
  const els = ['tts', 'podcast'].map(hostAudio)
  const evs = ['play', 'playing', 'pause', 'ended', 'emptied']
  els.forEach(el => evs.forEach(e => el.addEventListener(e, fn)))
  return () => els.forEach(el => evs.forEach(e => el.removeEventListener(e, fn)))
}

export const useNowPlayingBookId = () => useSyncExternalStore(subscribe, compute)
