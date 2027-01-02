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

// Anillo de progreso grande para el trabajo en marcha
function Anillo({ pct, centro, sub }) {
  const r = 34, c = 2 * Math.PI * r, p = Math.max(0, Math.min(100, pct || 0))
  return (
    <div className="job-anillo">
      <svg viewBox="0 0 80 80" width="92" height="92">
        <circle cx="40" cy="40" r={r} className="job-anillo-fondo" />
        <circle cx="40" cy="40" r={r} className="job-anillo-valor" strokeDasharray={`${(p / 100) * c} ${c}`} transform="rotate(-90 40 40)" />
      </svg>
      <div className="job-anillo-texto"><strong>{centro}</strong><span>{sub}</span></div>
    </div>
  )
}

// Tiempo estimado: unos 3 s por capítulo con «Apunte» (lotes de 10 por llamada)
const minutosDe = (caps) => Math.max(1, Math.round(caps * 3 / 60))

function Estado({ estado }) {
  if (estado === 'terminado') return <span className="job-pill ok"><CheckCircle2 size={13} /> Terminado</span>
  if (estado === 'detenido') return <span className="job-pill idle"><PauseCircle size={13} /> Detenida</span>
  if (estado === 'interrumpido') return <span className="job-pill wait"><PauseCircle size={13} /> Interrumpido</span>
  if (estado === 'esperando cuota') return <span className="job-pill wait"><PauseCircle size={13} /> Esperando cuota</span>
  if (estado === 'ejecutando') return <span className="job-pill run"><Loader2 size={13} className="spin" /> En marcha</span>
  return <span className="job-pill idle"><Clock size={13} /> En cola</span>
}

// Ajustes → Trabajos: qué está haciendo la app en segundo plano y si espera cuota de IA
export default function JobsPanel() {
  const [d, setD] = useState(null)
  const [err, setErr] = useState(false)
  const [base, setBase] = useState(null)   // capítulos con «Apunte» al abrir la pantalla, para enseñar cuántos se han añadido desde entonces

  useEffect(() => {
    let vivo = true
    const cargar = () => analysisAPI.jobs().then(r => { if (vivo) { setD(r.data); setErr(false); setBase(b => b ?? { n: r.data.resumenes?.nuevos ?? 0, t: Date.now() }) } }).catch(() => vivo && setErr(true))
    cargar()
    const t = setInterval(cargar, 5000)
    return () => { vivo = false; clearInterval(t) }
  }, [])

  if (!d) return <div className="jobs-panel"><p className="jobs-vacio">{err ? 'No se pudo cargar el estado de los trabajos.' : 'Cargando…'}</p></div>
  const { ia, cola, resumenes, autores: a, trabajos, worker } = d
  const relanzar = async () => {
    try {
      const { data } = await analysisAPI.relanzarCola()
      alert(`Encolados ${data.encolados} libros.${data.relanzados?.length ? ` Pasadas relanzadas: ${data.relanzados.join(', ')}.` : ''} ${data.activo ? 'Ya hay uno en marcha.' : 'Aún no hay ninguno en marcha.'} En espera: ${data.en_espera}.`)
    } catch { alert('No se pudo relanzar la cola.') }
  }

  // Lo que el worker ejecuta de verdad (hace una sola cosa a la vez), con nombres legibles
  const ETIQUETAS = { fill_years_task: ['fill_years', 'Completar carátulas, sinopsis y años'], fix_authors_task: ['fix_authors', 'Arreglar autores'] }
  const accion = async (fn, ok) => { try { await fn(); alert(ok) } catch { alert('No se pudo hacer') } }
  const ahora = (worker?.activas || []).map(t => {
    const e = ETIQUETAS[t.nombre]
    if (e) return { libro: false, id: e[0], etiqueta: e[1], detalle: trabajos.find(x => x.id === e[0])?.detalle, minutos: t.minutos }
    return { libro: Boolean(cola.activo), etiqueta: t.nombre, minutos: t.minutos }
  }).filter(t => !t.libro || cola.activo)
  if (ahora.length === 0 && cola.activo && cola.activo.hace_seg <= 90) ahora.push({ libro: true })   // sin datos del worker: se fía del libro activo
  const colaEsperaWorker = Boolean(cola.activo) && !ahora.some(t => t.libro)   // el libro activo aún no ha arrancado: el worker está con otra cosa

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
      </section>

      {/* 1 · Lo que se está haciendo AHORA */}
      <section className="job-card">
        <h3><span className="job-num-sec">1</span> Haciendo ahora <span className="job-sec-nota">(lo único que el worker ejecuta de verdad)</span></h3>
        {ahora.length === 0
          ? <p className="job-nota">Nada en ejecución en este momento.</p>
          : ahora.map((t, i) => t.libro
            ? (() => {
                const a = cola.activo
                const parado = a.hace_seg > 90
                const faltaActivo = resumenes.por_libro.find(l => a.titulo && a.titulo.startsWith(l.titulo))?.faltan ?? null
                return (
                  <div key={i} className="job-ahora-bloque job-ahora-grande">
                    <Anillo pct={a.pct} centro={`${a.pct}%`} sub="del libro" />
                    <div className="job-ahora-info">
                      <p className="job-ahora"><span className={`job-pulso ${parado ? 'espera' : ''}`} />{a.fase === 'phase7' && <span className="job-etiqueta">AUTOR</span>}<strong>{a.titulo}</strong></p>
                      <p className="job-nota">{PASOS[a.fase] ? `${PASOS[a.fase]} · ` : ''}{a.mensaje}{a.modelo ? ` · ${a.modelo}` : ''}{a.detalle ? ` · ${a.detalle}` : ''}</p>
                      {faltaActivo != null && <p className="job-nota">Quedan <strong>{faltaActivo}</strong> capítulos por completar en este libro (~{minutosDe(faltaActivo)} min).</p>}
                    </div>
                    <p className={parado ? 'job-wait job-ancho' : 'job-ok job-ancho'}>{parado ? `⏳ Sin actividad desde hace ${Math.round(a.hace_seg / 60)} min.` : `● Trabajando · última actividad hace ${a.hace_seg} s`}</p>
                  </div>)
              })()
            : (
              <div key={i} className="job-ahora-bloque">
                <p className="job-ahora"><span className="job-pulso" /><strong>{t.etiqueta}</strong></p>
                <div className="job-barra-vivo"><div className="job-barra-vivo-relleno" style={{ width: '100%' }} /></div>
                {t.detalle && <p className="job-nota">{t.detalle}</p>}
                <p className="job-ok">● En marcha{t.minutos != null ? ` desde hace ${t.minutos} min` : ''}</p>
                <p className="job-nota">Es una pasada larga sobre los datos de los autores (consulta fuentes externas que limitan el ritmo). Mientras corre, los resúmenes esperan.</p>
                {t.id && <button className="premium-btn secondary" style={{ justifyContent: 'center' }}
                  onClick={() => window.confirm('Se detiene esta pasada para que avance la cola de resúmenes. No se pierde nada: al reanudarla retoma lo que falte. ¿Detenerla?') && accion(() => analysisAPI.pararPasada(t.id), 'Pasada detenida. Reanúdala desde «En cola» cuando acabe la cola de resúmenes.')}>
                  Detener esta pasada y dar paso a los resúmenes
                </button>}
              </div>
            ))}
        {colaEsperaWorker && (
          <p className="job-wait">⏳ El libro «{cola.activo.titulo}» ya tiene su turno pero espera a que el worker acabe lo anterior: hace una sola cosa a la vez.</p>
        )}
      </section>

      {/* 2 · Lo que viene después, en orden */}
      <section className="job-card">
        <h3><span className="job-num-sec">2</span> En cola <span className="job-sec-nota">(lo siguiente, por orden)</span></h3>
        <ol className="job-cola-lista">
          {colaEsperaWorker && <li><span>{cola.activo.titulo} · {PASOS[cola.activo.fase] || 'Resúmenes'}</span><span className="job-pill idle">Siguiente</span></li>}
          {cola.esperando.map((t, i) => {
            const f = resumenes.por_libro.find(l => t.startsWith(l.titulo))?.faltan
            return (
              <li key={i}>
                <span>{/foto y biograf/i.test(t) && <span className="job-etiqueta">AUTOR</span>}{t.replace(' · rehacer resúmenes', '')}
                  {f != null && <span className="job-nota"> · {f} capítulos · ~{minutosDe(f)} min</span>}
                </span>
                <span className="job-num">#{i + 1 + (colaEsperaWorker ? 1 : 0)}</span>
              </li>)
          })}
          {cola.n_esperando > cola.esperando.length && <li><span className="job-nota">… y {cola.n_esperando - cola.esperando.length} libros más</span></li>}
          {trabajos.filter(t => ['en cola', 'interrumpido', 'detenido'].includes(t.estado)).map(t => (
            <li key={t.id}><span>{t.nombre}{t.estado === 'en cola' ? <span className="job-nota"> · lenta: espera a que acabe la cola de libros (mejor de noche)</span> : ''}{t.estado === 'interrumpido' ? <span className="job-nota"> · sin actividad desde las {t.actualizado}; se vuelve a lanzar con «Relanzar la cola ahora»</span> : ''}</span>
              {t.estado === 'detenido'
                ? <button className="premium-btn secondary" onClick={() => accion(() => analysisAPI.reanudarPasada(t.id), 'Pasada reanudada: se ejecutará cuando el worker quede libre.')}>Reanudar</button>
                : <Estado estado={t.estado} />}</li>
          ))}
        </ol>
        {!colaEsperaWorker && cola.n_esperando === 0 && !trabajos.some(t => ['en cola', 'interrumpido', 'detenido'].includes(t.estado)) && <p className="job-nota">No hay nada esperando turno.</p>}
        {cola.pausada && <p className="job-wait">La cola está pausada.</p>}
        <p className="job-nota">Orden: de lo más rápido a lo más lento. Primero los libros (con menos capítulos pendientes antes) y al final las pasadas de autores, que consultan fuentes externas y tardan horas: se hacen solas cuando la cola de libros está vacía.</p>

        <h4 className="job-sub">Formato nuevo de los resúmenes</h4>
        <details className="job-detalles">
          <summary>¿Qué está haciendo?</summary>
          <p className="job-expl">
            Añade el «Apunte» (un breve análisis de 2-3 frases al final) a los resúmenes de capítulo que todavía no lo tienen. Trabaja
            <strong> libro a libro</strong>: lee el resumen que ya existe, escribe el apunte y lo añade; no vuelve a resumir el capítulo. Los libros
            siguen analizados y, si la IA se queda sin cuota, la cola espera y sigue sola.
          </p>
        </details>
        <Barra hecho={resumenes.nuevos} total={resumenes.total} etiqueta="Capítulos con «Apunte» al final" />
        {base && (() => {
          const hechos = resumenes.nuevos - base.n
          const min = Math.max(1, (Date.now() - base.t) / 60000)
          if (hechos <= 0) return <p className="job-nota">Aún no se ha añadido ninguno desde que abriste esta pantalla.</p>
          const ritmo = hechos / min
          const quedan = ritmo > 0 ? Math.round(resumenes.viejos / ritmo) : null
          return <p className="job-nota">+{hechos} capítulos desde que abriste esta pantalla (hace {Math.round(min)} min) · ritmo ~{ritmo.toFixed(1)} por minuto{min >= 2 && quedan ? ` · a este paso quedan ~${quedan >= 90 ? `${Math.floor(quedan / 60)} h ${quedan % 60} min` : `${quedan} min`}` : ''}</p>
        })()}
        {resumenes.viejos === 0
          ? <p className="job-ok">✓ Todos los resúmenes están en el formato nuevo.</p>
          : <>
              <p className="job-nota">Quedan <strong>{resumenes.viejos}</strong> capítulos en <strong>{resumenes.por_libro.length}</strong> libros:</p>
              <ul className="job-lista">
                {resumenes.por_libro.map(l => (
                  <li key={l.titulo} className={cola.activo && cola.activo.titulo && cola.activo.titulo.startsWith(l.titulo) ? 'activo' : ''}>
                    <span>{l.titulo}</span><span className="job-num">{l.faltan} capítulos</span>
                  </li>
                ))}
              </ul>
            </>}
        <button className="premium-btn secondary" style={{ justifyContent: 'center', marginTop: '0.6rem' }} onClick={relanzar}>Relanzar la cola ahora</button>
      </section>

      <section className="job-card">
        <h3><span className="job-num-sec">3</span> Datos de autores <span className="job-sec-nota">(resultado acumulado, no lo que se hace ahora)</span></h3>
        <Barra hecho={a.ed_idioma} total={a.ed_isbn} etiqueta="Idioma de las ediciones conocido" />
        <Barra hecho={a.limpias} total={a.obras} etiqueta="Bibliografías limpiadas con la IA (repetidos y traducciones)" />
        <Barra hecho={a.con_foto} total={a.autores} etiqueta="Autores con foto" />
        <Barra hecho={a.con_bio} total={a.autores} etiqueta="Autores con biografía" />
        <Barra hecho={a.obras - a.sin_portada} total={a.obras} etiqueta="Obras de las bibliografías con carátula" />
        <Barra hecho={a.obras - a.sin_sinopsis} total={a.obras} etiqueta="Obras de las bibliografías con sinopsis" />
        <p className="job-nota">Fichas de la biblioteca sin carátula: {a.fichas_sin_portada} · sin idioma conocido (con ISBN): {a.fichas_sin_idioma}</p>
      </section>

      <section className="job-card">
        <h3><span className="job-num-sec">4</span> Historial de pasadas <span className="job-sec-nota">(terminadas o esperando cuota)</span></h3>
        {trabajos.filter(t => !['ejecutando', 'en cola', 'interrumpido', 'detenido'].includes(t.estado)).length === 0 && <p className="job-nota">Ninguna pasada terminada todavía.</p>}
        {trabajos.filter(t => !['ejecutando', 'en cola', 'interrumpido', 'detenido'].includes(t.estado)).map(t => (
          <div key={t.id} className="job-row">
            <div className="job-row-top"><strong>{t.nombre}</strong><Estado estado={t.estado} /></div>
            <p className="job-nota">{t.detalle}{t.estado === 'esperando cuota' && t.reintento ? ` · próximo intento sobre las ${t.reintento}` : ''}{t.actualizado ? ` · actualizado a las ${t.actualizado}` : ''}</p>
            <button className="premium-btn secondary" style={{ justifyContent: 'center' }}
              onClick={() => window.confirm(`Se vuelve a ejecutar «${t.nombre}» ahora. Retoma lo que falte. ¿Continuar?`) && accion(() => analysisAPI.reanudarPasada(t.id), 'Lanzada: aparecerá en «Haciendo ahora» en unos segundos.')}>
              Volver a ejecutar ahora
            </button>
          </div>
        ))}
      </section>
    </div>
  )
}
