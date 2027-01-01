import React, { useMemo, useRef, useEffect } from 'react'
import { useReadProgress } from '../utils/readAlong'
import './ReadText.css'

/**
 * Texto con «punto de lectura»: mientras suena, marca con fondo amarillo la frase que se está leyendo.
 * La posición es aproximada (se reparte por caracteres según el avance del audio).
 *   type/itemId: qué audio le corresponde (synopsis, author, global_summary o chapter + id del capítulo)
 *   before: caracteres que se leen antes de este texto; total: caracteres de todo lo que se lee
 */
export default function ReadText({ text, type, itemId = null, before = 0, total }) {
  const p = useReadProgress()
  const markRef = useRef(null)
  const sentences = useMemo(() => {
    const out = []
    const re = /[^.!?…\n]+[.!?…]*\s*|\n+/g
    let m
    while ((m = re.exec(text || '')) !== null) out.push({ start: m.index, txt: m[0] })
    return out
  }, [text])

  const mine = p.type === type && p.fraction != null && (type !== 'chapter' || String(p.chapterId) === String(itemId))
  let idx = -1
  if (mine) {
    const local = p.fraction * (total || (text || '').length) - before
    if (local >= 0 && local < (text || '').length) {
      idx = sentences.findIndex((s, i) => local >= s.start && (i === sentences.length - 1 || local < sentences[i + 1].start))
    }
  }

  // Si la frase marcada se sale de la pantalla, se acerca suavemente
  useEffect(() => {
    const el = markRef.current
    if (!el || idx < 0) return
    const r = el.getBoundingClientRect()
    const h = window.innerHeight
    if (r.top < h * 0.15 || r.bottom > h * 0.8) el.scrollIntoView({ block: 'center', behavior: 'smooth' })
  }, [idx])

  if (idx < 0) return <>{text}</>
  return (
    <>
      {sentences.map((s, i) => i === idx
        ? <mark key={i} ref={markRef} className="read-mark">{s.txt}</mark>
        : <React.Fragment key={i}>{s.txt}</React.Fragment>)}
    </>
  )
}
