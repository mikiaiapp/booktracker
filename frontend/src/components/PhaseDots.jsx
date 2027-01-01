import React from 'react'
import './PhaseDots.css'

// Una bola por fase del análisis: verde = hecha, naranja = en curso / a medias, gris claro = sin empezar
export const PHASES = [
  { n: 1, label: 'Ficha' },
  { n: 2, label: 'Capítulos' },
  { n: 3, label: 'Resúmenes' },
  { n: 4, label: 'Personajes' },
  { n: 5, label: 'Ensayo y mapa' },
  { n: 6, label: 'Podcast' },
  { n: 7, label: 'Autor' },
]

/**
 * book   → el libro (phase1_done … phase6_done)
 * phase  → fase activa según la cola ("phase3"…), si el libro se está procesando ahora
 * pct    → avance de la fase activa (la fase 7 se da por hecha al llegar a 100)
 */
export function phaseStates(book, phase, pct = 0) {
  const current = /^phase(\d)$/.exec(phase || '')?.[1]
  const cur = current ? parseInt(current) : null
  const states = PHASES.map(({ n }) => {
    if (n <= 6 && book?.[`phase${n}_done`]) return 'done'
    if (n === 7 && cur === 7 && pct >= 100) return 'done'
    if (n === 7 && cur == null && book?.status === 'complete') return 'done'
    return 'todo'
  })
  if (cur) {
    // fase activa: en curso (naranja) salvo que ya esté completa
    if (states[cur - 1] !== 'done') states[cur - 1] = 'doing'
  } else if (phase === 'starting' || phase === 'queued' || book?.status === 'incomplete') {
    // sin fase concreta: la primera pendiente es la que toca
    const i = states.findIndex(s => s === 'todo')
    if (i >= 0 && (phase === 'starting' || states.some(s => s === 'done'))) states[i] = 'doing'
  }
  return states
}

const TEXT = { done: 'completada', doing: 'en curso', todo: 'sin empezar' }

export default function PhaseDots({ book, phase, pct, labels = false, small = false }) {
  const states = phaseStates(book, phase, pct)
  return (
    <div className={`phase-dots ${small ? 'small' : ''} ${labels ? 'with-labels' : ''}`} role="list" aria-label="Fases del análisis">
      {PHASES.map((p, i) => (
        <div key={p.n} className="phase-dot-item" role="listitem" title={`${p.label}: ${TEXT[states[i]]}`}>
          <span className={`phase-ball ${states[i]}`} />
          {labels && <span className="phase-ball-label">{p.label}</span>}
        </div>
      ))}
    </div>
  )
}
