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
  const { ia, cola, resumenes, autores: a, trabajos, worker } = d
  const relanzar = async () => {
    try {
      const { data } = await analysisAPI.relanzarCola()
      alert(`Encolados ${data.encolados} libros. ${data.activo ? 'Ya hay uno en marcha.' : 'Aún no hay ninguno en marcha.'} En espera: ${data.en_espera}.`)
    } catch { alert('No se pudo relanzar la cola.') }
  }

  return (
    <div className="jobs-panel">
      <section className="job-card">
        <h3><Activity size={16} /> Inteligencia artificial</h3>
        {ia.con_cuota
          ? <p className="job-ok">✓ Disponible: los trabajos que usan la IA avanzan.</p>
          : <p className="job-wait">⏸ Sin cuota: los trabajos que usan la IA esperan. Se reintenta sobre las <strong>{ia.reintento}</strong>.</p>}
        <p className="job-nota">Hora de referencia del servidor: {d.ahora}</p>
        {worker && (
          <p className="job-nota">
            Worker: {worker.vivo ? '✓ responde' : '✗ no responde'}
            {worker.activas?.length > 0 ? ` · ejecuta: ${worker.activas.map(t => `${t.nombre.replace('process_book_', '').replace('_task', '')}${t.minutos != null ? ` (${t.minutos} min)` : ''}`).join(', ')}` : ' · sin tarea en ejecución'}
            {worker.reservadas > 0 ? ` · ${worker.reservadas} esperando turno` : ''}
          </p>
        )}
        <button className="premium-btn secondary" style={{ justifyContent: 'center' }} onClick={relanzar}>Relanzar la cola ahora</button>
      </section>

      <section className="job-card">
        <h3>Cola de análisis · formato nuevo de los resúmenes</h3>
        <p className="job-expl">
          La cola está <strong>añadiendo el «Apunte»</strong> (un breve análisis de 2-3 frases al final) a los resúmenes de capítulo que todavía no lo tienen.
          Trabaja <strong>libro a libro</strong>: lee el resumen que ya existe, escribe el apunte y lo añade; no vuelve a resumir el capítulo.
          Mientras tanto los libros siguen analizados y, si la IA se queda sin cuota, la cola espera y sigue sola.
        </p>

        <h4 className="job-sub">Ahora</h4>
        {cola.activo
          ? <p><strong>{cola.activo.titulo}</strong>{PASOS[cola.activo.fase] ? ` · ${PASOS[cola.activo.fase]}` : ''}<br />
              <span className="job-nota">{cola.activo.mensaje}{cola.activo.modelo ? ` · ${cola.activo.modelo}` : ''}</span></p>
          : <p className="job-nota">
              {resumenes.viejos > 0 && !cola.pausada && ia.con_cuota
                ? 'La cola está vacía y quedan resúmenes por hacer: se vuelve a llenar sola en unos minutos (si no se hace, entra de nuevo en Biblioteca).'
                : 'La cola está parada: no hay ningún libro en marcha.'}
            </p>}
        {cola.pausada && <p className="job-wait">La cola está pausada.</p>}

        <h4 className="job-sub">Progreso</h4>
        <Barra hecho={resumenes.nuevos} total={resumenes.total} etiqueta="Capítulos con «Apunte» al final" />

        <h4 className="job-sub">Por hacer</h4>
        {resumenes.viejos === 0
          ? <p className="job-ok">✓ Todos los resúmenes están en el formato nuevo.</p>
          : <>
              <p className="job-nota">Quedan <strong>{resumenes.viejos}</strong> capítulos en <strong>{resumenes.por_libro.length}</strong> libros{cola.n_esperando > 0 ? ` (${cola.n_esperando} libros esperando turno en la cola)` : ''}:</p>
              <ul className="job-lista">
                {resumenes.por_libro.map(l => (
                  <li key={l.titulo} className={cola.activo && cola.activo.titulo && cola.activo.titulo.startsWith(l.titulo) ? 'activo' : ''}>
                    <span>{l.titulo}</span><span className="job-num">{l.faltan} capítulos</span>
                  </li>
                ))}
              </ul>
            </>}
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
