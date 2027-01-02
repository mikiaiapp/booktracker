import React from 'react'
import './PhaseDots.css'

// Una bola por apartado del libro, igual que las pestañas de la ficha del libro:
// verde = hecho, naranja = en curso o a medias, gris claro = sin empezar.
//   Ficha (ficha y autor) · Capítulos (capítulos y sus resúmenes) · Personajes · Resumen global · Mapa mental · Podcast
export const PHASES = [
  { key: 'ficha', label: 'Ficha' },
  { key: 'capitulos', label: 'Capítulos' },
  { key: 'personajes', label: 'Personajes' },
  { key: 'resumen', label: 'Resumen' },
  { key: 'mapa', label: 'Mapa' },
  { key: 'podcast', label: 'Podcast' },
]

// Fase de la cola (1-7) → bola que se está trabajando
const BOLA_DE_FASE = { 1: 0, 2: 1, 3: 1, 4: 2, 6: 5, 7: 0 }

/**
 * book   → el libro (phase1_done … phase6_done, has_global_summary, has_mindmap)
 * phase  → fase activa según la cola ("phase3"…), si el libro se está procesando ahora
 * pct    → avance de la fase activa
 */
export function phaseStates(book, phase, pct = 0) {
  const b = book || {}
  const hasSummary = b.has_global_summary ?? b.phase5_done
  const hasMap = b.has_mindmap ?? b.phase5_done
  const hecho = [
    Boolean(b.phase1_done),
    Boolean(b.phase2_done && b.phase3_done),
    Boolean(b.phase4_done),
    Boolean(hasSummary),
    Boolean(hasMap),
    Boolean(b.phase6_done),
  ]
  const states = hecho.map(d => (d ? 'done' : 'todo'))
  // Capítulos a medias: el libro ya está troceado pero faltan resúmenes
  if (!hecho[1] && b.phase2_done) states[1] = 'doing'

  const cur = /^phase(\d)$/.exec(phase || '')?.[1]
  const n = cur ? parseInt(cur) : null
  if (n) {
    // la bola activa está en curso (naranja) salvo que ya esté completa
    const i = n === 5 ? (states[3] !== 'done' ? 3 : 4) : BOLA_DE_FASE[n]
    if (i != null && states[i] !== 'done') states[i] = 'doing'
    if (n === 7 && states[0] === 'done' && pct < 100) states[0] = 'doing'   // el autor forma parte de la ficha
  } else if (phase === 'starting' || phase === 'queued' || b.status === 'incomplete') {
    // sin fase concreta: la primera pendiente es la que toca
    const i = states.findIndex(s => s === 'todo')
    if (i >= 0 && (phase === 'starting' || states.some(s => s === 'done'))) states[i] = 'doing'
  }
  return states
}

const TEXT = { done: 'completado', doing: 'en curso', todo: 'sin empezar' }

export default function PhaseDots({ book, phase, pct, labels = false, small = false, onPhase = null }) {
  const states = phaseStates(book, phase, pct)
  return (
    <div className={`phase-dots ${small ? 'small' : ''} ${labels ? 'with-labels' : ''}`} role="list" aria-label="Apartados del libro">
      {PHASES.map((p, i) => (
        <div key={p.key} className="phase-dot-item" role="listitem" title={`${p.label}: ${TEXT[states[i]]}`}>
          {onPhase ? (
            <button type="button" className={`phase-ball phase-ball-btn ${states[i]}`} aria-label={`Rehacer ${p.label}`}
              onClick={(e) => { e.preventDefault(); e.stopPropagation(); onPhase(p, states[i]) }} />
          ) : <span className={`phase-ball ${states[i]}`} />}
          {labels && <span className="phase-ball-label">{p.label}</span>}
        </div>
      ))}
    </div>
  )
}
