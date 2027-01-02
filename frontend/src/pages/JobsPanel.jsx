import React, { useEffect, useState } from 'react'
import { Activity, Loader2, PauseCircle, CheckCircle2, Clock } from 'lucide-react'
import { analysisAPI } from '../utils/api'
import './JobsPanel.css'

const PASOS = { phase1: 'Ficha', phase2: 'Capítulos', phase3: 'Resúmenes', phase4: 'Personajes', phase5: 'Resumen global y mapa', phase6: 'Podcast', phase7: 'Autor' }

function Barra({ hecho, total, etiqueta }) {
  const pct = total > 0 ? Math.min(100, Math.round((hecho / total) * 100)) : 100
  return (
    <div className="job-row">
      <div className="job-row-top"><span>{etiqueta}</span><span className="job-num">{hecho} de {total} · {pct} %</span></div>
      <div className="job-bar"><div className="job-bar-fill" style={{ width: `${pct}%` }} /></div>
    </div>
  )
}

function Estado({ estado }) {
  if (estado === 'terminado') return <span className="job-pill ok"><CheckCircle2 size={13} /> Terminado</span>
  if (estado === 'esperando cuota') return <span className="job-pill wait"><PauseCircle size={13} /> Esperando cuota</span>
  if (estado === 'ejecutando') return <span className="job-pill run"><Loader2 size={13} className="spin" /> En marcha</span>
  return <span className="job-pill idle"><Clock size={13} /> En cola</span>
}

// Ajustes → Trabajos: qué está haciendo la app en segundo plano y si espera cuota de IA
export default function JobsPanel() {
  const [d, setD] = useState(null)
  const [err, setErr] = useState(false)

  useEffect(() => {
    let vivo = true
    const cargar = () => analysisAPI.jobs().then(r => { if (vivo) { setD(r.data); setErr(false) } }).catch(() => vivo && setErr(true))
    cargar()
    const t = setInterval(cargar, 5000)
    return () => { vivo = false; clearInterval(t) }
  }, [])

  if (!d) return <div className="jobs-panel"><p className="jobs-vacio">{err ? 'No se pudo cargar el estado de los trabajos.' : 'Cargando…'}</p></div>
  const { ia, cola, resumenes, autores: a, trabajos } = d

  return (
    <div className="jobs-panel">
      <section className="job-card">
        <h3><Activity size={16} /> Inteligencia artificial</h3>
        {ia.con_cuota
          ? <p className="job-ok">✓ Disponible: los trabajos que usan la IA avanzan.</p>
          : <p className="job-wait">⏸ Sin cuota: los trabajos que usan la IA esperan. Se reintenta sobre las <strong>{ia.reintento}</strong>.</p>}
        <p className="job-nota">Hora de referencia del servidor: {d.ahora}</p>
      </section>

      <section className="job-card">
        <h3>Cola de análisis</h3>
        {cola.activo
          ? <p><strong>{cola.activo.titulo}</strong> · {PASOS[cola.activo.fase] || cola.activo.fase || ''}<br /><span className="job-nota">{cola.activo.mensaje}{cola.activo.modelo ? ` · ${cola.activo.modelo}` : ''}</span></p>
          : <p className="job-nota">Nada en marcha.</p>}
        {cola.n_esperando > 0 && <p className="job-nota">{cola.n_esperando} esperando turno: {cola.esperando.join(' · ')}{cola.n_esperando > cola.esperando.length ? '…' : ''}</p>}
        {cola.pausada && <p className="job-wait">La cola está pausada.</p>}
      </section>

      <section className="job-card">
        <h3>Resúmenes en el formato nuevo</h3>
        <Barra hecho={resumenes.nuevos} total={resumenes.total} etiqueta="Capítulos con «Apunte» al final" />
        <p className="job-nota">{resumenes.viejos === 0 ? 'Todos los resúmenes están en el formato nuevo.' : `${resumenes.viejos} capítulos por rehacer (se hacen libro a libro, por orden alfabético). La IA no siempre añade el «Apunte».`}</p>
      </section>

      <section className="job-card">
        <h3>Autores</h3>
        <Barra hecho={a.ed_idioma} total={a.ed_isbn} etiqueta="Idioma de las ediciones conocido" />
        <Barra hecho={a.limpias} total={a.obras} etiqueta="Bibliografías limpiadas con la IA (repetidos y traducciones)" />
        <Barra hecho={a.con_foto} total={a.autores} etiqueta="Autores con foto" />
        <Barra hecho={a.con_bio} total={a.autores} etiqueta="Autores con biografía" />
        <Barra hecho={a.obras - a.sin_portada} total={a.obras} etiqueta="Obras de las bibliografías con carátula" />
        <Barra hecho={a.obras - a.sin_sinopsis} total={a.obras} etiqueta="Obras de las bibliografías con sinopsis" />
        <p className="job-nota">Fichas de la biblioteca sin carátula: {a.fichas_sin_portada} · sin idioma conocido (con ISBN): {a.fichas_sin_idioma}</p>
      </section>

      <section className="job-card">
        <h3>Pasadas en segundo plano</h3>
        {trabajos.length === 0 && <p className="job-nota">Ninguna pasada registrada todavía. Se lanzan con «Noche de trabajo» o al abrir Autores.</p>}
        {trabajos.map(t => (
          <div key={t.id} className="job-row">
            <div className="job-row-top"><strong>{t.nombre}</strong><Estado estado={t.estado} /></div>
            <p className="job-nota">{t.detalle}{t.estado === 'esperando cuota' && t.reintento ? ` · próximo intento sobre las ${t.reintento}` : ''}{t.actualizado ? ` · actualizado a las ${t.actualizado}` : ''}</p>
          </div>
        ))}
      </section>
    </div>
  )
}
