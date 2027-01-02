from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, or_, func
from pydantic import BaseModel
from typing import Optional
import os
import re
import asyncio
import uuid
import glob
import time
import threading

from app.core.config import settings
from app.core.security import get_current_user
from app.core.database import get_user_db
from app.models.user import User
from app.models.book import Book, AnalysisJob, Chapter, Character

router = APIRouter()


async def get_db(current_user: User = Depends(get_current_user)):
    async for session in get_user_db(current_user.id):
        yield session


# ── Fase 1: Identificación ────────────────────────────────────

@router.post("/{book_id}/phase1")
async def trigger_phase1(
    book_id: str,
    force: bool = False,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Book).where(Book.id == book_id))
    book = result.scalar_one_or_none()
    if not book:
        raise HTTPException(404, "Book not found")
    if getattr(book, 'shared_by_user_id', None) is not None:
        raise HTTPException(400, "Operación no permitida en libros compartidos")

    from app.workers.queue_manager import enqueue as q_enqueue
    phases = ["1", "2", "3", "4", "podcast"] if force else ["1"]
    q_enqueue(current_user.id, book_id, book.title, phases=phases, force=force)
    
    book.status = "queued"
    book.phase1_done = False
    await db.commit()
    return {"status": "enqueued", "force": force}


# ── Fase 2: Capítulos (Estructura y Resúmenes) ────────────────

@router.post("/{book_id}/phase2")
async def trigger_phase2(
    book_id: str,
    force: bool = False,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Book).where(Book.id == book_id))
    book = result.scalar_one_or_none()
    if not book: raise HTTPException(404, "Book not found")
    if getattr(book, 'shared_by_user_id', None) is not None:
        raise HTTPException(400, "Operación no permitida en libros compartidos")
    
    from app.workers.queue_manager import enqueue as q_enqueue
    q_enqueue(current_user.id, book_id, book.title, phases=["2"], force=force)
    
    book.status = "queued"
    book.phase2_done = False
    await db.commit()
    return {"status": "enqueued", "book_id": book_id}


# ── Fase 3: Personajes ────────────────────────────────────────

@router.post("/{book_id}/phase3")
async def trigger_phase3(
    book_id: str,
    force: bool = False,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Book).where(Book.id == book_id))
    book = result.scalar_one_or_none()
    if not book: raise HTTPException(404, "Book not found")
    if getattr(book, 'shared_by_user_id', None) is not None:
        raise HTTPException(400, "Operación no permitida en libros compartidos")
    
    from app.workers.queue_manager import enqueue as q_enqueue
    # Frontend P3 -> Backend P4 (Characters)
    q_enqueue(current_user.id, book_id, book.title, phases=["4"], force=force)
    
    book.status = "queued"
    book.phase3_done = False
    await db.commit()
    return {"status": "enqueued", "book_id": book_id}


# ── Fase 4: Resumen Global (Ensayo) ───────────────────────────

# Bola de fase → (fase de cola por la que se empieza, banderas que se apagan)
_REHACER_DESDE = {
    "ficha": ("1", ["phase1_done"]),   # solo la ficha: no se vuelve a trocear el libro ni se pierden capítulos
    "capitulos": ("3", ["phase3_done", "phase4_done", "phase5_done", "phase6_done"]),
    "personajes": ("4", ["phase4_done", "phase5_done", "phase6_done"]),
    "resumen": ("5", ["phase5_done", "phase6_done"]),
    "mapa": ("5", ["phase5_done", "phase6_done"]),
    "podcast": ("podcast", ["phase6_done"]),
}


@router.post("/{book_id}/redo-from/{fase}")
async def redo_from_phase(
    book_id: str,
    fase: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Rehace un apartado (bola de fase) y, por cadena, los siguientes."""
    if fase not in _REHACER_DESDE:
        raise HTTPException(400, "Fase desconocida")
    book = (await db.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
    if not book:
        raise HTTPException(404, "Book not found")
    if getattr(book, 'shared_by_user_id', None) is not None:
        raise HTTPException(400, "Operación no permitida en libros compartidos")
    inicio, banderas = _REHACER_DESDE[fase]
    for b in banderas:
        setattr(book, b, False)
    book.status = "queued"
    await db.commit()
    from app.workers.queue_manager import enqueue as q_enqueue
    fases = {"1": ["1"], "3": ["3", "4", "podcast"], "4": ["4", "podcast"],
             "5": ["5", "podcast"], "podcast": ["podcast"]}[inicio]
    q_enqueue(current_user.id, book_id, book.title, phases=fases, force=True)
    return {"status": "enqueued", "book_id": book_id, "desde": fase}


@router.post("/{book_id}/phase4")
async def trigger_phase4(
    book_id: str,
    force: bool = False,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Book).where(Book.id == book_id))
    book = result.scalar_one_or_none()
    if not book: raise HTTPException(404, "Book not found")
    if getattr(book, 'shared_by_user_id', None) is not None:
        raise HTTPException(400, "Operación no permitida en libros compartidos")
    
    from app.workers.queue_manager import enqueue as q_enqueue
    # Frontend P4 -> Backend P5 (Global Summary)
    q_enqueue(current_user.id, book_id, book.title, phases=["5"], force=force)
    
    book.status = "queued"
    book.has_global_summary = False
    await db.commit()
    return {"status": "enqueued", "book_id": book_id}


# Endpoint legacy "phase3b" — redirige a phase4
@router.post("/{book_id}/phase3b")
async def trigger_phase3b(
    book_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Alias de /phase4 para compatibilidad con versiones anteriores."""
    return await trigger_phase4(book_id=book_id, current_user=current_user, db=db)


# ── Resumen de un capítulo individual ────────────────────────
# Si al terminar todos los capítulos están listos y Fase 4 está vacía, la encadena.

@router.post("/{book_id}/chapter/{chapter_id}/summarize")
async def summarize_single_chapter(
    book_id: str,
    chapter_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Book).where(Book.id == book_id))
    book = result.scalar_one_or_none()
    if not book:
        raise HTTPException(404, "Book not found")
    if getattr(book, 'shared_by_user_id', None) is not None:
        raise HTTPException(400, "Operación no permitida en libros compartidos")

    ch_result = await db.execute(
        select(Chapter).where(Chapter.id == chapter_id, Chapter.book_id == book_id)
    )
    chapter = ch_result.scalar_one_or_none()
    if not chapter:
        raise HTTPException(404, "Chapter not found")
    if not chapter.raw_text:
        raise HTTPException(400, "Chapter has no text to summarize")

    # Invalidar la caché de audio de este capítulo (cualquier voz)
    try:
        import glob as _glob
        for f in _glob.glob(os.path.join(settings.AUDIO_DIR, current_user.id, f"tts_{book_id}_chapter_{chapter_id}*.mp3")):
            os.remove(f)
    except Exception as e:
        print(f"Error removing cached TTS file: {e}")

    # Por la COLA de proceso (antes iba por libre: sin cola, sin espera por cuota y con un fallo marcaba el libro en error):
    # el capítulo pasa a pendiente y se reanuda el libro, que resume este y los demás pendientes, uno tras otro.
    chapter.summary_status = "pending"
    book.phase3_done = False
    book.status = "incomplete"
    book.error_msg = None
    await db.commit()
    from app.workers.queue_manager import enqueue as q_enqueue
    pos = q_enqueue(current_user.id, book_id, book.title, phases=["3"], force=False)
    return {"status": "enqueued", "position": pos, "chapter_id": chapter_id}


# ── Fase 5: Mapa Mental ───────────────────────────────────────

@router.post("/{book_id}/phase5")
async def trigger_phase5(
    book_id: str,
    force: bool = False,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Book).where(Book.id == book_id))
    book = result.scalar_one_or_none()
    if not book:
        raise HTTPException(404, "Book not found")

    from app.workers.queue_manager import enqueue as q_enqueue
    q_enqueue(current_user.id, book_id, book.title, phases=["5"], force=force)
    
    book.status = "queued"
    book.error_msg = None
    await db.commit()
    return {"status": "enqueued", "book_id": book_id}


# ── Fase 6: Podcast ───────────────────────────────────────────

@router.post("/{book_id}/podcast")
async def trigger_podcast(
    book_id: str,
    force: bool = False,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Book).where(Book.id == book_id))
    book = result.scalar_one_or_none()
    if not book:
        raise HTTPException(404, "Book not found")
    if getattr(book, 'shared_by_user_id', None) is not None:
        raise HTTPException(400, "Operación no permitida en libros compartidos")

    from app.workers.queue_manager import enqueue as q_enqueue
    q_enqueue(current_user.id, book_id, book.title, phases=["podcast"], force=force)
    
    book.status = "queued"
    book.error_msg = None
    await db.commit()
    return {"status": "enqueued", "book_id": book_id}


# ── Reparación Global de Eventos Clave ───────────────────────

@router.post("/{book_id}/resummarize")
async def resummarize_book(
    book_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Rehace los resúmenes de todos los capítulos de un libro (estilo narrativo actual)."""
    book = (await db.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
    if not book:
        raise HTTPException(404, "Book not found")
    if getattr(book, "shared_by_user_id", None) is not None:
        raise HTTPException(400, "Operación no permitida en libros compartidos")
    from app.workers.queue_manager import enqueue as q_enqueue
    q_enqueue(current_user.id, book_id, book.title, phases=["3"], force=True)
    return {"status": "enqueued", "book_id": book_id}


async def _encolar_restyle(uid: str, db) -> int:
    """Pone en la cola (fase 3r) los libros con capítulos cuyo resumen tiene el formato antiguo: sin «Apunte» o con «En este capítulo…»."""
    from app.workers.queue_manager import enqueue as q_enqueue
    from sqlalchemy import func as F, or_ as OR
    n = 0
    libros = (await db.execute(select(Book).order_by(Book.title))).scalars().all()
    pendientes = []
    for b in libros:
        if getattr(b, "shared_by_user_id", None) is not None or b.status in ("shell", "shell_error"):
            continue
        if not b.file_path or str(b.file_path).lower() in ("none", "null"):
            continue
        viejos = (await db.execute(select(F.count(Chapter.id)).where(
            Chapter.book_id == b.id,
            Chapter.summary_status.in_(["done", "pending"]),
            F.length(F.coalesce(Chapter.raw_text, "")) >= 200,
            F.length(F.coalesce(Chapter.summary, "")) > 50,
            ~Chapter.summary.like("%Apunte:%"),
        ))).scalar() or 0
        if viejos:
            pendientes.append((viejos, b))
    # De lo más rápido a lo más lento: primero los libros con menos capítulos pendientes
    for viejos, b in sorted(pendientes, key=lambda x: (x[0], x[1].title or "")):
        q_enqueue(uid, b.id, f"{b.title} · rehacer resúmenes", phases=["3r"], force=False)
        n += 1
    return n


@router.post("/resummarize-all")
async def resummarize_all(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    «Noche de trabajo»: pone en la cola, uno tras otro, (1) la biografía y la bibliografía de cada autor y (2) los resúmenes de
    capítulos de cada libro con el estilo narrativo. Los libros que ya están rehechos solo completan lo pendiente. Si la IA se
    queda sin cuota, la cola espera a que se restablezca y sigue sola.
    """
    from app.workers.queue_manager import enqueue as q_enqueue, get_state
    from app.workers.tasks import _finalize_book_status
    from sqlalchemy import func as F
    books = (await db.execute(select(Book).order_by(Book.title))).scalars().all()
    propios = [b for b in books if getattr(b, "shared_by_user_id", None) is None and b.status not in ("shell", "shell_error")
               and b.file_path and str(b.file_path).lower() not in ("none", "null")]
    state = get_state(current_user.id) or {}
    en_cola = {e.get("book_id") for e in (state.get("queue") or [])} | ({state["active"]} if state.get("active") else set())

    # Libros que quedaron con el estado «queued» sin estar realmente en la cola: se recalcula su estado real
    for b in propios:
        if b.status == "queued" and b.id not in en_cola:
            try:
                await _finalize_book_status(db, b)
            except Exception as e:
                print(f"[NOCHE] Estado de «{b.title}»: {e}")

    # 1) Autores: primero se ARREGLAN (foto, idioma de las ediciones, bibliografías limpias) y después se completan carátulas y años;
    #    y solo a los que no tienen biografía (o es muy corta) se les vuelve a pedir a la IA (fase 7)
    from app.workers.tasks import fix_authors_task, fill_years_task
    from app.workers.queue_manager import job_set
    job_set(current_user.id, "fix_authors", "en cola", "Esperando su turno")
    job_set(current_user.id, "fill_years", "en cola", "Se ejecuta al terminar el arreglo de autores")
    fix_authors_task.apply_async(args=[current_user.id], link=fill_years_task.si(current_user.id))

    por_autor = {}
    for b in propios:
        a = (b.author or "").strip().lower()
        if a:
            por_autor.setdefault(a, []).append(b)
    autores = 0
    for a, libros_autor in por_autor.items():
        bio = max((len(x.author_bio or "") for x in libros_autor), default=0)
        if bio < 1000:
            b0 = libros_autor[0]
            q_enqueue(current_user.id, b0.id, f"Autor: {b0.author}", phases=["7f"], force=False)
            autores += 1

    # 2) Resúmenes. Un libro con capítulos pendientes REANUDA (solo esos: los ya hechos son del estilo nuevo, porque al rehacer
    #    se reinician todos y se van rehaciendo); uno sin ninguno pendiente y con solo resúmenes antiguos se rehace entero.
    rehacer = completar = 0
    for b in propios:
        tot = (await db.execute(select(F.count(Chapter.id)).where(Chapter.book_id == b.id))).scalar() or 0
        if not tot:
            continue
        hechos = (await db.execute(select(F.count(Chapter.id)).where(Chapter.book_id == b.id, Chapter.summary_status == "done"))).scalar() or 0
        pend = (await db.execute(select(F.count(Chapter.id)).where(
            Chapter.book_id == b.id,
            F.length(F.coalesce(Chapter.raw_text, "")) >= 200,
            Chapter.summary_status.notin_(["done", "skipped"])))).scalar() or 0
        nuevos = (await db.execute(select(F.count(Chapter.id)).where(Chapter.book_id == b.id, Chapter.summary.like("%Apunte:%")))).scalar() or 0
        if pend > 0:
            b.phase3_done = False          # si no, la fase se da por hecha y no hace nada
            b.status = "incomplete"
            b.error_msg = None
            q_enqueue(current_user.id, b.id, b.title, phases=["3"], force=False)
            completar += 1
    restyle = await _encolar_restyle(current_user.id, db)
    await db.commit()
    return {"status": "ok", "restyle": restyle, "autores": autores, "arreglo_autores": True, "rehacer": rehacer, "completar": completar, "enqueued": autores + rehacer + completar}


async def _worker_info() -> dict:
    """Qué tiene el worker de Celery ejecutando y esperando (hay un solo hueco)."""
    w = {"vivo": False, "activas": [], "reservadas": 0, "reservadas_nombres": []}
    try:
        from app.workers.celery_app import celery_app
        def _insp():
            i = celery_app.control.inspect(timeout=2)
            return i.ping(), i.active(), i.reserved(), i.scheduled()
        ping, act, res, sch = await asyncio.to_thread(_insp)
        w["vivo"] = bool(ping)
        for tareas in (act or {}).values():
            for t in tareas:
                desde = t.get("time_start")
                w["activas"].append({"nombre": t.get("name", ""), "minutos": int((time.time() - desde) / 60) if desde else None})
        for tareas in (res or {}).values():
            w["reservadas_nombres"] += [t.get("name", "") for t in tareas]
        for tareas in (sch or {}).values():   # reprogramadas (esperan su hora, p. ej. las pasadas que ceden el turno a la cola de libros)
            w["reservadas_nombres"] += [(t.get("request") or {}).get("name", "") for t in tareas]
        w["reservadas"] = len(w["reservadas_nombres"])
    except Exception as e:
        w["error"] = type(e).__name__
    return w


@router.get("/jobs")
async def jobs_panel(
    response: Response,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Estado de los trabajos en segundo plano, para Ajustes → Trabajos: IA (¿hay cuota?), cola, resúmenes al formato nuevo y autores."""
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    await _migraciones(current_user, db)
    import json as _json
    from app.workers.queue_manager import get_state, jobs_all, cuota_hasta
    from app.services.biblio_dedupe import RC_VERSION
    from app.core.timeutil import hora_local
    from sqlalchemy import func as F, or_ as OR

    # IA
    ch = cuota_hasta(current_user.id)
    ia = {"con_cuota": not ch, "reintento": hora_local(ch) if ch else None}

    # Cola de análisis
    st = get_state(current_user.id)
    titulos = {b.id: b.title for b in (await db.execute(select(Book))).scalars().all()}
    activo = None
    if st.get("active"):
        inf = (st.get("infos") or {}).get(st["active"]) or {}
        # los trabajos con título propio («Autor · foto y biografía», «Libro · rehacer resúmenes») se muestran con él, no con el del libro
        t_prop = inf.get("title", "")
        activo = {"titulo": t_prop if " · " in t_prop and "rehacer res" not in t_prop else titulos.get(st["active"], t_prop), "fase": inf.get("phase"), "mensaje": inf.get("msg"),
                  "modelo": inf.get("model"), "detalle": inf.get("detail"),
                  "pct": int(float(inf.get("pct") or 0)), "hace_seg": int(time.time() - float(inf.get("ts") or time.time()))}
    cola = {"pausada": bool(st.get("paused")), "activo": activo,
            "esperando": [(e.get("title") if " · " in (e.get("title") or "") and "rehacer res" not in e.get("title", "") else titulos.get(e.get("book_id"), e.get("title", "")))
                          for e in (st.get("queue") or [])][:8],
            "n_esperando": len(st.get("queue") or [])}

    # Resúmenes al formato nuevo («Apunte» al final)
    base = [Chapter.summary_status == "done", F.length(F.coalesce(Chapter.raw_text, "")) >= 200, F.length(F.coalesce(Chapter.summary, "")) > 50]
    propios = select(Book.id).where(Book.file_path.isnot(None), Book.file_path.notin_(["", "none", "null"]), Book.shared_by_user_id.is_(None))
    total = (await db.execute(select(F.count(Chapter.id)).where(Chapter.book_id.in_(propios), *base))).scalar() or 0
    nuevos = (await db.execute(select(F.count(Chapter.id)).where(
        Chapter.book_id.in_(propios), *base, Chapter.summary.like("%Apunte:%")))).scalar() or 0
    por_libro = (await db.execute(
        select(Book.title, F.count(Chapter.id)).join(Chapter, Chapter.book_id == Book.id)
        .where(Book.id.in_(propios), *base, ~Chapter.summary.like("%Apunte:%"))
        .group_by(Book.id, Book.title).order_by(F.count(Chapter.id), Book.title))).all()
    resumenes = {"total": total, "nuevos": nuevos, "viejos": total - nuevos,
                 "por_libro": [{"titulo": t, "faltan": n} for t, n in por_libro]}

    # Autores
    filas = (await db.execute(select(Book.author, Book.author_bibliography, Book.author_photo, Book.author_bio)
                              .where(Book.phase3_done == True, Book.author.isnot(None)))).all()   # noqa: E712
    vistos, a = set(), dict(autores=0, con_foto=0, con_bio=0, ed_idioma=0, ed_isbn=0, limpias=0, obras=0, sin_portada=0, sin_sinopsis=0)
    for autor, bib, foto, bio in filas:
        if autor in vistos:
            continue
        vistos.add(autor)
        bib = [e for e in (bib or []) if isinstance(e, dict)]
        a["autores"] += 1
        a["con_foto"] += bool(foto)
        a["con_bio"] += bool(bio and len(bio) >= 1000)
        for e in bib:
            a["obras"] += 1
            if e.get("isbn"):
                a["ed_isbn"] += 1
                a["ed_idioma"] += "edlang" in e
            a["limpias"] += e.get("rc") == RC_VERSION   # la versión de las reglas de limpieza (antes estaba fijada a 2 y el contador marcaba 0)
            a["sin_portada"] += not e.get("cover_url")
            a["sin_sinopsis"] += not e.get("synopsis")
    fichas = select(F.count(Book.id)).where(Book.author.isnot(None), OR(Book.file_path.is_(None), Book.file_path.in_(["", "none", "null"])))
    a["fichas_sin_portada"] = (await db.execute(fichas.where(OR(Book.cover_url.is_(None), Book.cover_url == ""),
                                                             OR(Book.cover_local.is_(None), Book.cover_local == "")))).scalar() or 0
    a["fichas_sin_idioma"] = (await db.execute(fichas.where(OR(Book.language.is_(None), Book.language == ""),
                                                            Book.isbn.isnot(None), Book.isbn != ""))).scalar() or 0

    # Trabajos sueltos
    nombres = {"fix_authors": "Arreglar autores", "fill_years": "Completar carátulas, sinopsis y años"}
    trabajos = []
    for k, d in (jobs_all(current_user.id) or {}).items():
        trabajos.append({"id": k, "nombre": nombres.get(k, k), "estado": d.get("estado"), "detalle": d.get("detalle"), "espera": bool(d.get("espera_cola")),
                         "actualizado": hora_local(d.get("ts")) if d.get("ts") else None,
                         "reintento": hora_local(d["reintento_ts"]) if d.get("reintento_ts") else None,
                         "reintentos": d.get("reintentos")})
    # Diagnóstico del worker (hay un solo hueco: una tarea larga deja esperando a las demás)
    worker = await _worker_info()
    # Lo que el registro dice que está «en marcha» o «en cola» pero el worker no tiene ni ejecutando ni esperando, quedó interrumpido
    # (un reinicio, un fallo): se enseña como tal en vez de fingir que trabaja.
    tareas_de = {"fix_authors": "fix_authors_task", "fill_years": "fill_years_task"}
    vivas = {t["nombre"] for t in worker["activas"]} | set(worker.get("reservadas_nombres", []))
    for t in trabajos:
        if worker["vivo"] and t["estado"] in ("ejecutando", "en cola") and not t.get("espera") and tareas_de.get(t["id"]) not in vivas:
            t["estado"] = "interrumpido"
    return {"ia": ia, "cola": cola, "resumenes": resumenes, "autores": a, "trabajos": trabajos, "worker": worker, "ahora": hora_local()}


@router.post("/relanzar-cola")
async def relanzar_cola(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Vuelve a encolar ya (sin esperar a la autorreparación) los libros con resúmenes sin «Apunte»."""
    from app.workers.queue_manager import get_state, resume
    resume(current_user.id)
    n = await _encolar_restyle(current_user.id, db)
    # Pasadas de autores que el registro da por «en marcha» pero el worker no tiene: se vuelven a lanzar
    relanzados = []
    w = await _worker_info()
    if w["vivo"]:
        from app.workers.queue_manager import jobs_all
        from app.workers.tasks import fix_authors_task, fill_years_task
        vivas = {t["nombre"] for t in w["activas"]} | set(w["reservadas_nombres"])
        for nombre, d in (jobs_all(current_user.id) or {}).items():
            if d.get("estado") in ("ejecutando", "en cola") and not d.get("espera_cola"):
                if nombre == "fix_authors" and "fix_authors_task" not in vivas:
                    fix_authors_task.apply_async(args=[current_user.id])
                    relanzados.append(nombre)
                elif nombre == "fill_years" and "fill_years_task" not in vivas:
                    fill_years_task.delay(current_user.id)
                    relanzados.append(nombre)
    if n == 0:
        from app.workers.queue_manager import lanzar_pasadas_pendientes, job_get as _jg
        if any((_jg(current_user.id, x) or {}).get("espera_cola") for x in ("fix_authors", "fill_years")):
            r_lanz = lanzar_pasadas_pendientes(current_user.id)   # pasadas que cedieron el turno: la cola de libros ya está vacía
            relanzados.append("pasadas de autores en espera")
    st = get_state(current_user.id) or {}
    return {"encolados": n, "relanzados": relanzados, "activo": bool(st.get("active")), "en_espera": len(st.get("queue") or [])}


@router.post("/fill-years")
async def fill_years(current_user: User = Depends(get_current_user)):
    """Busca en segundo plano el año de publicación de los libros y obras sin él."""
    from app.workers.tasks import fill_years_task
    from app.workers.queue_manager import _r
    from app.workers.queue_manager import job_get
    if (job_get(current_user.id, "fill_years") or {}).get("estado") == "detenido":
        return {"status": "detenido"}       # la paró Miki a mano: no se relanza sola al abrir la app
    if not _r().set(f"btq:{current_user.id}:fill_years:2027-01-02b", "1", nx=True, ex=3600):
        return {"status": "reciente"}       # como mucho una pasada por hora
    t = fill_years_task.delay(current_user.id)
    return {"status": "processing", "task_id": t.id}


_TAREAS_PASADA = {"fix_authors": "fix_authors_task", "fill_years": "fill_years_task"}


@router.post("/jobs/{nombre}/parar")
async def parar_pasada(nombre: str, current_user: User = Depends(get_current_user)):
    """Detiene una pasada de autores (la que tiene el único hueco del worker) para que avance la cola. Es idempotente: al reanudarla
    retoma lo que falte, no se pierde nada."""
    if nombre not in _TAREAS_PASADA:
        raise HTTPException(404, "Pasada desconocida")
    from app.workers.celery_app import celery_app
    from app.workers.queue_manager import job_set

    def _parar():
        i = celery_app.control.inspect(timeout=2)
        tareas = [t for v in list((i.active() or {}).values()) + list((i.reserved() or {}).values()) for t in v]
        ids = [t["id"] for t in tareas if t.get("name") == _TAREAS_PASADA[nombre]]
        for tid in ids:
            celery_app.control.revoke(tid, terminate=True, signal="SIGTERM")
        return len(ids)

    n = await asyncio.to_thread(_parar)
    job_set(current_user.id, nombre, "detenido", "Detenida a mano desde Trabajos; se retoma con «Reanudar»")
    return {"detenidas": n}


@router.post("/jobs/{nombre}/reanudar")
async def reanudar_pasada(nombre: str, current_user: User = Depends(get_current_user)):
    if nombre not in _TAREAS_PASADA:
        raise HTTPException(404, "Pasada desconocida")
    from app.workers.tasks import fix_authors_task, fill_years_task
    from app.workers.queue_manager import job_set
    job_set(current_user.id, nombre, "en cola", "Reanudada a mano")
    if nombre == "fix_authors":
        fix_authors_task.apply_async(args=[current_user.id], link=fill_years_task.si(current_user.id))
    else:
        fill_years_task.delay(current_user.id)
    return {"status": "en cola"}


@router.post("/repair-all-events")
async def repair_all_events(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from sqlalchemy import or_
    from app.workers.queue_manager import enqueue as q_enqueue

    # 1. Buscar todos los libros del usuario
    res = await db.execute(select(Book))
    books = res.scalars().all()
    
    enqueued_count = 0
    for book in books:
        # 2. Para cada libro, ver si tiene capítulos con resumen pero sin key_events
        ch_res = await db.execute(
            select(Chapter).where(
                Chapter.book_id == book.id,
                Chapter.summary != None,
                or_(Chapter.key_events == None, Chapter.key_events == "[]", Chapter.key_events == "")
            ).limit(1) # Basta con que falte uno
        )
        if (await ch_res.first()):
            # 3. Encolar para reparación
            q_enqueue(current_user.id, book.id, book.title, phases=["repair"])
            enqueued_count += 1

    return {"status": "ok", "enqueued": enqueued_count}


# ── Cancelación ────────────────────────────────────────────────

# ── Queue Management ──────────────────────────────────────────

async def _migraciones(current_user, db):
    """Migraciones únicas tras un despliegue (cada una con su clave en Redis). Se llama al consultar la cola y al abrir Ajustes → Trabajos."""
    from app.workers.queue_manager import get_state
    # Migración única (pedida por Miki el 2/1/2027): rehacer al formato nuevo («Apunte» final) los resúmenes antiguos. Se lanza sola la
    # primera vez que se abre la app tras el despliegue; después ya no se repite.
    try:
        from app.workers.queue_manager import _r as _rr
        if _rr().set(f"btq:{current_user.id}:migr:apunte_v3", "1", nx=True):
            n = await _encolar_restyle(current_user.id, db)
            print(f"[MIGRACIÓN] Formato «Apunte»: {n} libros en cola")
    except Exception as e:
        print(f"[MIGRACIÓN] {e}")

    # Autorreparación: si la cola está parada (ni libro activo ni esperando, ni pausada ni sin cuota) y quedan resúmenes sin «Apunte»,
    # se vuelven a encolar. Antes solo se hacía una vez tras el despliegue y, si la cola se vaciaba por un reinicio, quedaba parada.
    try:
        from app.workers.queue_manager import _r as _r3, cuota_hasta
        st0 = get_state(current_user.id) or {}
        if (not st0.get("active") and not st0.get("queue") and not st0.get("paused") and not cuota_hasta(current_user.id)
                and _r3().set(f"btq:{current_user.id}:restyle_check", "1", nx=True, ex=300)):
            n = await _encolar_restyle(current_user.id, db)
            if n:
                print(f"[COLA] Cola parada con resúmenes por hacer: {n} libros vuelven a la cola")
            else:
                from app.workers.queue_manager import lanzar_pasadas_pendientes
                lanzar_pasadas_pendientes(current_user.id)   # no quedan libros: toca lo lento
    except Exception as e:
        print(f"[COLA] Autorreparación del formato nuevo: {e}")

    # Migración única (pedida por Miki el 2/1/2027): completar fotos y biografías de autores (fase 7 de un libro de cada autor al que le
    # falte algo) y, cuando la cola de libros quede vacía, la limpieza de bibliografías con la IA («arreglar autores»).
    try:
        from app.workers.queue_manager import _r as _r4, enqueue as _enq4, job_set as _js4, lanzar_pasadas_pendientes as _lp4
        if _r4().set(f"btq:{current_user.id}:migr:autores_v3", "1", nx=True):
            libros4 = [b for b in (await db.execute(select(Book).where(Book.phase3_done == True, Book.author.isnot(None)).order_by(Book.title))).scalars().all()   # noqa: E712
                       if getattr(b, "shared_by_user_id", None) is None]
            vistos4, n4 = set(), 0
            for b in libros4:
                a = (b.author or "").strip().lower()
                if not a or a in vistos4:
                    continue
                vistos4.add(a)
                mismos = [x for x in libros4 if (x.author or "").strip().lower() == a]
                if not any(x.author_photo for x in mismos) or not any(x.author_bio for x in mismos):
                    _enq4(current_user.id, b.id, f"{b.author} · foto y biografía", phases=["7"])
                    n4 += 1
            _js4(current_user.id, "fix_authors", "en cola", "Limpieza de bibliografías con la IA: espera a que acabe lo anterior", espera_cola=True)
            _lp4(current_user.id)
            print(f"[MIGRACIÓN] Autores: {n4} fichas de autor en cola y limpieza de bibliografías pendiente")
    except Exception as e:
        print(f"[MIGRACIÓN] autores v3: {e}")

    # Migración única: la pasada de «arreglar autores» que estuviera en marcha se pierde al reiniciar el servicio (el despliegue de
    # los Trabajos); se relanza una vez. Es idempotente: retoma lo que falte (idiomas, IA, carátulas).
    try:
        from app.workers.queue_manager import _r as _r2, job_set as _js2
        if _r2().set(f"btq:{current_user.id}:migr:autores_v2", "1", nx=True):
            from app.workers.tasks import fix_authors_task as _fa, fill_years_task as _fy
            _js2(current_user.id, "fix_authors", "en cola", "Relanzado tras el despliegue")
            _js2(current_user.id, "fill_years", "en cola", "Se ejecuta al terminar el arreglo de autores")
            _fa.apply_async(args=[current_user.id], link=_fy.si(current_user.id))
            print("[MIGRACIÓN] Arreglo de autores relanzado")
    except Exception as e:
        print(f"[MIGRACIÓN] autores: {e}")


@router.get("/queue")
async def get_queue_state(
    response: Response,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    from app.workers.queue_manager import get_state, on_done
    state = get_state(current_user.id)
    
    # Auto-limpieza: Si hay libros en 'infos' pero ya están marcados como complete en DB, limpiar Redis
    active_id = state.get("active")
    if active_id:
        res = await db.execute(select(Book).where(Book.id == active_id))
        book = res.scalar_one_or_none()
        if book and book.status == "complete":
            # Un libro ya completo puede estar EN MARCHA legítimamente (formato nuevo «3r», autor, podcast…): solo es un resto viejo si
            # la cola no lo está trabajando para eso y lleva tiempo sin novedades. Antes cada consulta de la cola (la app la pide a cada
            # rato) daba por terminado el libro en marcha, saltaba al siguiente y el trabajo se abortaba sin hacer nada.
            import json as _j
            from app.workers.queue_manager import _r as _rc
            try:
                aph = _j.loads(_rc().get(f"btq:{current_user.id}:aphases") or "[]")
            except Exception:
                aph = []
            ts_act = float((state.get("infos", {}).get(active_id) or {}).get("ts") or 0)
            en_trabajo = bool(aph) and str(aph[0]) in ("3r", "7", "7f", "repair", "podcast", "6")
            if not en_trabajo and time.time() - ts_act > 900:
                on_done(current_user.id, active_id)
                state = get_state(current_user.id) # Refrescar estado tras limpieza

    await _migraciones(current_user, db)
    state = get_state(current_user.id)

    # Regla: un libro «en proceso» SIEMPRE está en la cola (activo o esperando). Si no lo está (reinicios, cola perdida…), quedó
    # huérfano y se vuelve a encolar enseguida. Como mucho una comprobación cada 30 s y un reintento por libro cada 30 min.
    try:
        from app.workers.queue_manager import _r, enqueue as q_enqueue
        r = _r()
        if not state.get("paused") and r.set(f"btq:{current_user.id}:orphan_check", "1", nx=True, ex=30):
            en_cola = {e.get("book_id") for e in (state.get("queue") or [])} | ({state["active"]} if state.get("active") else set())
            en_proceso = ("queued", "uploaded", "identifying", "identified", "analyzing", "analyzing_structure", "structuring", "structured", "summarizing")
            huerfanos = (await db.execute(select(Book).where(Book.status.in_(en_proceso)))).scalars().all()
            for b in huerfanos:
                if b.id in en_cola or getattr(b, "shared_by_user_id", None) is not None or not b.file_path:
                    continue
                ts = float((state.get("infos", {}).get(b.id) or {}).get("ts") or 0)
                if ts and time.time() - ts < 120:
                    continue          # margen de dos minutos por si justo está cambiando de fase
                if not r.set(f"btq:{current_user.id}:orphan:{b.id}", "1", nx=True, ex=1800):
                    continue
                print(f"[COLA] Libro huérfano «{b.title}» ({b.status}): se vuelve a encolar")
                q_enqueue(current_user.id, b.id, b.title)
            state = get_state(current_user.id)
    except Exception as e:
        print(f"[COLA] Autorreparación: {e}")

    return state


@router.post("/queue/pause")
async def pause_queue(
    current_user: User = Depends(get_current_user)
):
    from app.workers.queue_manager import pause
    pause(current_user.id)
    return {"status": "paused"}


@router.post("/queue/resume")
async def resume_queue(
    current_user: User = Depends(get_current_user)
):
    from app.workers.queue_manager import resume
    resume(current_user.id)
    return {"status": "resumed"}


@router.delete("/queue")
async def clear_queue(
    current_user: User = Depends(get_current_user)
):
    from app.workers.queue_manager import cancel_all
    cancel_all(current_user.id)
    return {"status": "cleared"}


@router.delete("/queue/{book_id}")
async def cancel_book_queue(
    book_id: str,
    current_user: User = Depends(get_current_user)
):
    from app.workers.queue_manager import cancel
    res = cancel(current_user.id, book_id)
    return {"status": res}


# ── Status ────────────────────────────────────────────────────

@router.get("/{book_id}/status")
async def get_status(
    book_id: str,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    result = await db.execute(select(Book).where(Book.id == book_id))
    book = result.scalar_one_or_none()
    
    if not book:
        raise HTTPException(404, f"Book status not found: {book_id}")

    is_shared = bool(getattr(book, 'shared_by_user_id', None) and getattr(book, 'original_book_id', None))
    shared_by_user_id = getattr(book, 'shared_by_user_id', None)
    original_book_id = getattr(book, 'original_book_id', None)

    target_book = book
    target_book_id = book_id
    target_user_id = current_user.id

    jobs = []
    chapters = []
    has_characters = False

    if is_shared:
        target_user_id = shared_by_user_id
        target_book_id = original_book_id
        try:
            async for owner_db in get_user_db(shared_by_user_id):
                orig_result = await owner_db.execute(select(Book).where(Book.id == original_book_id))
                loaded_orig = orig_result.scalar_one_or_none()
                if loaded_orig:
                    target_book = loaded_orig

                jobs_result = await owner_db.execute(
                    select(AnalysisJob).where(AnalysisJob.book_id == original_book_id).order_by(AnalysisJob.created_at.desc())
                )
                jobs = jobs_result.scalars().all()

                ch_result = await owner_db.execute(select(Chapter).where(Chapter.book_id == original_book_id))
                chapters = ch_result.scalars().all()

                char_count_res = await owner_db.execute(select(Character).where(Character.book_id == original_book_id))
                has_characters = len(char_count_res.scalars().all()) > 0
                break
        except Exception as e:
            print(f"[API ERROR] get_status shared book error: {e}")
            target_book = book
            target_user_id = current_user.id
            target_book_id = book_id
    else:
        # Auto-recuperación: Si el status en DB es de procesamiento pero no hay nada activo en Redis
        from app.workers.queue_manager import get_state, on_done
        from app.workers.tasks import _finalize_book_status
        
        q_state = get_state(current_user.id)
        is_in_redis = (q_state.get("active") == book_id) or (book_id in q_state.get("infos", {}))
        
        # Si el libro dice estar procesando pero no está en Redis, forzar re-evaluación
        if book.status in ("queued", "identifying", "analyzing", "structuring", "summarizing") and not is_in_redis:
            print(f"[RECOVERY] Book {book_id} stuck in status '{book.status}' without Redis task. Finalizing...")
            await _finalize_book_status(db, book)
            # Si después de finalizar sigue igual o cambia a complete, aseguramos limpieza de Redis
            on_done(current_user.id, book_id)
        
        # Si el libro está completo, nos aseguramos de que no queden restos en Redis
        if book.status == "complete" and is_in_redis:
            on_done(current_user.id, book_id)

        jobs_result = await db.execute(
            select(AnalysisJob).where(AnalysisJob.book_id == book_id).order_by(AnalysisJob.created_at.desc())
        )
        jobs = jobs_result.scalars().all()

        ch_result = await db.execute(select(Chapter).where(Chapter.book_id == book_id))
        chapters  = ch_result.scalars().all()

        char_count_res = await db.execute(select(Character).where(Character.book_id == book_id))
        has_characters = len(char_count_res.scalars().all()) > 0

    total_ch  = len(chapters)
    done_ch   = sum(1 for c in chapters if c.summary_status == "done" and c.summary and len(c.summary) > 50)
    chapters_summarized = total_ch > 0 and done_ch == total_ch
    phase2_really_done = bool(target_book.phase2_done or chapters_summarized)
    phase3_really_done = bool(target_book.phase3_done or has_characters)

    # Detección robusta de audio para libros antiguos/legado
    possible_audio_paths = [
        target_book.podcast_audio_path,
        os.path.join(settings.AUDIO_DIR, target_user_id, f"{target_book_id}.mp3"),
        os.path.join(settings.AUDIO_DIR, f"{target_book_id}.mp3")
    ]
    if is_shared:
        possible_audio_paths.append(os.path.join(settings.AUDIO_DIR, current_user.id, f"{book_id}.mp3"))

    real_audio_found = None
    for p in possible_audio_paths:
        if p and os.path.exists(p):
            real_audio_found = p
            break

    podcast_exists = bool(target_book.podcast_script) and real_audio_found is not None
    
    real_duration = target_book.podcast_duration
    if podcast_exists and not real_duration:
        try:
            from mutagen.mp3 import MP3
            audio = MP3(real_audio_found)
            real_duration = int(audio.info.length)
        except Exception:
            if target_book.podcast_script:
                real_duration = int(len(target_book.podcast_script.split()) / 2.5)
            else:
                real_duration = 0

    return {
        "status":               target_book.status,
        "phase1_done":          target_book.phase1_done,
        "phase2_done":          phase2_really_done,
        "phase3_done":          phase3_really_done,
        "chapters_summarized":  chapters_summarized,
        "has_global_summary":   bool(target_book.global_summary and len(target_book.global_summary) > 50),
        "has_mindmap":          bool(target_book.mindmap_data and (isinstance(target_book.mindmap_data, dict) and len(str(target_book.mindmap_data)) > 20)),
        "podcast_done":         podcast_exists,
        "error_msg":            target_book.error_msg,
        "chapters_total":       total_ch,
        "chapters_done":        done_ch,
        "podcast_audio_path":   target_book.podcast_audio_path,
        "podcast_script":       target_book.podcast_script or "",
        "podcast_duration":     real_duration,
        "jobs": [
            {
                "phase":    j.phase,
                "status":   j.status,
                "progress": j.progress,
                "detail":   j.detail,
            }
            for j in jobs
        ],
    }



# ── Audio podcast ─────────────────────────────────────────────

@router.get("/{book_id}/podcast/audio")
async def get_podcast_audio(
    book_id: str,
    request: Request,
    token: Optional[str] = None,
):
    # 1. Obtener token del query parameter o de la cabecera Authorization
    auth_header = request.headers.get("Authorization")
    actual_token = None
    if auth_header and auth_header.startswith("Bearer "):
        actual_token = auth_header.split(" ")[1]
    elif token:
        actual_token = token

    if not actual_token:
        raise HTTPException(401, "Not authenticated")

    from jose import JWTError, jwt
    from app.core.config import settings
    from app.models.user import User
    from app.core.database import _global_session_factory, get_user_db

    credentials_exception = HTTPException(
        status_code=401,
        detail="Could not validate credentials",
    )
    try:
        payload = jwt.decode(actual_token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        user_id: str = payload.get("sub")
        if user_id is None or payload.get("temp"):
            raise credentials_exception
    except JWTError:
        raise credentials_exception

    async with _global_session_factory() as global_db:
        res = await global_db.execute(select(User).where(User.id == user_id))
        current_user = res.scalar_one_or_none()

    if not current_user:
        raise credentials_exception

    # 2. Utilizar base de datos del usuario
    async for db in get_user_db(current_user.id):
        result = await db.execute(select(Book).where(Book.id == book_id))
        book = result.scalar_one_or_none()
        
        if not book:
            raise HTTPException(404, "Podcast not available")
        if getattr(book, "read_upto", None) is not None:
            raise HTTPException(403, "Bloqueado por la lectura sin spoilers")

        is_shared = getattr(book, 'shared_by_user_id', None) is not None
        shared_by_user_id = getattr(book, 'shared_by_user_id', None)
        original_book_id = getattr(book, 'original_book_id', None)

        paths_to_try = []

        if is_shared and shared_by_user_id and original_book_id:
            # 1. Si es compartido, consultar ruta guardada en DB del propietario
            async for owner_db in get_user_db(shared_by_user_id):
                orig_res = await owner_db.execute(select(Book).where(Book.id == original_book_id))
                orig_b = orig_res.scalar_one_or_none()
                if orig_b and orig_b.podcast_audio_path:
                    paths_to_try.append(orig_b.podcast_audio_path)
                break
            # 2. Intentar carpeta del propietario con original_book_id
            paths_to_try.append(os.path.join(settings.AUDIO_DIR, shared_by_user_id, f"{original_book_id}.mp3"))
            paths_to_try.append(os.path.join(settings.AUDIO_DIR, f"{original_book_id}.mp3"))

        # 3. Intentar ruta guardada en DB del libro actual (si existe)
        if book.podcast_audio_path:
            paths_to_try.append(book.podcast_audio_path)
        
        # 4. Intentar ruta estándar actual
        paths_to_try.append(os.path.join(settings.AUDIO_DIR, current_user.id, f"{book.id}.mp3"))
        
        # 5. Intentar ruta legado (sin subcarpeta de usuario)
        paths_to_try.append(os.path.join(settings.AUDIO_DIR, f"{book.id}.mp3"))

        final_path = None
        for p in paths_to_try:
            if p and os.path.exists(p):
                final_path = p
                break
        
        if not final_path:
            import glob
            search_dirs = []
            if is_shared and shared_by_user_id:
                search_dirs.append((os.path.join(settings.AUDIO_DIR, shared_by_user_id), original_book_id))
            search_dirs.append((os.path.join(settings.AUDIO_DIR, current_user.id), book.id))

            for s_dir, s_id in search_dirs:
                if os.path.exists(s_dir):
                    matches = glob.glob(os.path.join(s_dir, f"{s_id}*.mp3"))
                    if matches:
                        final_path = matches[0]
                        break

        if not final_path:
            print(f"[API] Podcast no encontrado para {book.id} (Compartido: {is_shared}). Intentamos: {paths_to_try}")
            raise HTTPException(404, "El archivo de audio del podcast no se encuentra en el servidor.")

        return FileResponse(final_path, media_type="audio/mpeg")


# ── Muestra de Audio TTS para Ajustes ─────────────────────────

@router.delete("/{book_id}/tts/audio")
async def delete_tts_audio(
    book_id: str,
    type: str,
    chapter_id: Optional[str] = None,
    character_id: Optional[str] = None,
    current_user: User = Depends(get_current_user),
):
    """«Regenerar audio»: borra el audio guardado de un apartado (todas las voces) para que se genere de nuevo al reproducirlo."""
    if type not in ("synopsis", "author", "global_summary", "mindmap", "chapter", "character"):
        raise HTTPException(400, "Tipo no válido")
    seg = re.sub(r"[^a-zA-Z0-9_\-]", "_", book_id)
    if type == "chapter" and chapter_id:
        base = f"tts_{seg}_chapter_{re.sub(r'[^a-zA-Z0-9_-]', '_', chapter_id)}"
    elif type == "character" and character_id:
        base = f"tts_{seg}_character_{re.sub(r'[^a-zA-Z0-9_-]', '_', character_id)}"
    else:
        base = f"tts_{seg}_{type}"
    n = 0
    for f in glob.glob(os.path.join(settings.AUDIO_DIR, current_user.id, f"{base}_*.mp3")):
        try:
            os.remove(f)
            n += 1
        except Exception:
            pass
    return {"borrados": n}


@router.get("/tts/status")
async def tts_status(current_user: User = Depends(get_current_user)):
    """¿Está agotada la cuota de voz de algún motor? (se usa la voz de Microsoft hasta que se restablezca)"""
    from app.services.tts_service import tts_blocked_until
    out = {}
    for eng in ("gemini", "openai"):
        t = tts_blocked_until(eng)
        if t:
            from app.core.timeutil import hora_local
            out[eng] = {"hasta": hora_local(t)}
    return {"agotado": out}


@router.get("/tts/sample")
async def get_tts_sample(
    voice: str,
    request: Request,
    token: Optional[str] = None,
):
    auth_header = request.headers.get("Authorization")
    actual_token = None
    if auth_header and auth_header.startswith("Bearer "):
        actual_token = auth_header.split(" ")[1]
    elif token:
        actual_token = token

    if not actual_token:
        raise HTTPException(401, "Not authenticated")

    from jose import JWTError, jwt
    from app.core.config import settings
    from app.models.user import User
    from app.core.database import _global_session_factory

    credentials_exception = HTTPException(
        status_code=401,
        detail="Could not validate credentials",
    )
    try:
        payload = jwt.decode(actual_token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        user_id: str = payload.get("sub")
        if user_id is None or payload.get("temp"):
            raise credentials_exception
    except JWTError:
        raise credentials_exception

    async with _global_session_factory() as global_db:
        res = await global_db.execute(select(User).where(User.id == user_id))
        current_user = res.scalar_one_or_none()

    if not current_user:
        raise credentials_exception

    from app.services.tts_service import OPENAI_VOICES, GEMINI_VOICES, EDGE_VOICES, engine_for, synthesize_gemini_text, synthesize_edge_text, TTSQuotaError
    if voice not in OPENAI_VOICES and voice not in GEMINI_VOICES and voice not in EDGE_VOICES:
        raise HTTPException(400, "Voice not allowed")

    samples_dir = os.path.join(settings.AUDIO_DIR, "samples")
    os.makedirs(samples_dir, exist_ok=True)
    final_path = os.path.join(samples_dir, f"sample_{voice}_v2.mp3")

    if not os.path.exists(final_path):
        if engine_for(voice) == "edge":
            temp_path = final_path + ".tmp"
            try:
                await synthesize_edge_text(f"Hola, soy {voice.split('-')[2].replace('Neural', '')}. Así sonará la lectura de tus libros.", temp_path, voice)
                os.replace(temp_path, final_path)
            except Exception as e:
                if os.path.exists(temp_path):
                    os.remove(temp_path)
                raise HTTPException(500, f"No se pudo generar la muestra: {e}")
        elif engine_for(voice) == "gemini":
            gkey = (current_user.gemini_api_key or "").strip()
            if not gkey:
                raise HTTPException(400, "Para oír las voces de Gemini necesitas tu clave de Gemini (Ajustes → IA).")
            temp_path = final_path + ".tmp"
            try:
                await synthesize_gemini_text(f"Hola, soy {voice}. Así sonará la lectura de tus libros.", temp_path, gkey, voice)
                os.replace(temp_path, final_path)
            except TTSQuotaError as e:
                raise HTTPException(429, str(e))
            except Exception as e:
                if os.path.exists(temp_path):
                    os.remove(temp_path)
                raise HTTPException(500, f"No se pudo generar la muestra: {e}")
        else:
            keys = {
                "openai": current_user.openai_api_key,
                "gemini": current_user.gemini_api_key
            }
            text_to_speak = f"Hola, soy la voz {voice.title()}."
            temp_path = final_path + ".tmp"

            from fastapi.responses import StreamingResponse
            from app.services.tts_service import stream_synthesize_text

            return StreamingResponse(
                stream_synthesize_text(text_to_speak, temp_path, final_path, api_keys=keys, voice=voice),
                media_type="audio/mpeg"
            )

    headers = {
        "Cache-Control": "private, max-age=86400"
    }
    return FileResponse(final_path, media_type="audio/mpeg", headers=headers)


# ── Audio TTS para Sinopsis, Capítulos y Personajes ───────────

_tts_locks = {}
_tts_locks_guard = asyncio.Lock()

async def _get_tts_lock(cache_key: str) -> asyncio.Lock:
    async with _tts_locks_guard:
        if cache_key not in _tts_locks:
            _tts_locks[cache_key] = asyncio.Lock()
        return _tts_locks[cache_key]


def _mindmap_text(mm, title: str = "") -> str:
    """El mapa mental como texto para leerlo en voz alta: una frase por rama."""
    if not isinstance(mm, dict):
        return ""
    parts = [f"Mapa mental de {mm.get('center') or title}."]
    for br in mm.get("branches") or []:
        if not isinstance(br, dict):
            continue
        kids = [str(k) for k in (br.get("children") or []) if k]
        parts.append(f"{br.get('label', '')}." + (" " + "; ".join(kids) + "." if kids else ""))
    return " ".join(parts) if len(parts) > 1 else ""


@router.get("/{book_id}/tts/audio")
async def get_tts_audio(
    book_id: str,
    type: str,  # 'synopsis', 'author', 'global_summary', 'mindmap', 'chapter', 'character'
    request: Request,
    chapter_id: Optional[str] = None,
    character_id: Optional[str] = None,
    token: Optional[str] = None,
):
    # 1. Obtener token del query parameter o de la cabecera Authorization
    auth_header = request.headers.get("Authorization")
    actual_token = None
    if auth_header and auth_header.startswith("Bearer "):
        actual_token = auth_header.split(" ")[1]
    elif token:
        actual_token = token

    if not actual_token:
        raise HTTPException(401, "Not authenticated")

    from jose import JWTError, jwt
    from app.core.config import settings
    from app.models.user import User
    from app.core.database import _global_session_factory, get_user_db
    from app.services.tts_service import synthesize_text, resolve_voice

    credentials_exception = HTTPException(
        status_code=401,
        detail="Could not validate credentials",
    )
    try:
        payload = jwt.decode(actual_token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        user_id: str = payload.get("sub")
        if user_id is None or payload.get("temp"):
            raise credentials_exception
    except JWTError:
        raise credentials_exception

    async with _global_session_factory() as global_db:
        res = await global_db.execute(select(User).where(User.id == user_id))
        current_user = res.scalar_one_or_none()

    if not current_user:
        raise credentials_exception

    # 2. Utilizar base de datos del usuario
    async for db in get_user_db(current_user.id):
        result = await db.execute(select(Book).where(Book.id == book_id))
        book = result.scalar_one_or_none()
        
        if not book:
            all_b_res = await db.execute(select(Book))
            for b in all_b_res.scalars().all():
                if str(b.id).strip().lower() == str(book_id).strip().lower() or (getattr(b, 'original_book_id', None) and str(b.original_book_id).strip().lower() == str(book_id).strip().lower()):
                    book = b
                    break

        if not book:
            raise HTTPException(404, "Book not found")

        # Lectura sin spoilers: no se lee en voz alta lo que revela más allá del capítulo leído
        lim = getattr(book, "read_upto", None)
        if lim is not None:
            if type in ("global_summary", "mindmap", "podcast"):
                raise HTTPException(403, "Bloqueado por la lectura sin spoilers")
            if type == "chapter" and chapter_id:
                ch_l = (await db.execute(select(Chapter).where(Chapter.id == chapter_id))).scalar_one_or_none()
                if ch_l is not None and ch_l.order > lim:
                    raise HTTPException(403, "Capítulo bloqueado por la lectura sin spoilers")

        is_shared = bool(getattr(book, 'shared_by_user_id', None) and getattr(book, 'original_book_id', None))
        shared_by_user_id = getattr(book, 'shared_by_user_id', None)
        original_book_id = getattr(book, 'original_book_id', None)

        source_book = book
        source_book_id = book_id
        owner_user = None

        chapter = None
        character = None
        text_to_speak = ""
        from app.services.tts_service import resolve_voice
        voice = resolve_voice(getattr(current_user, 'tts_voice', None) or 'alloy',
                              bool((current_user.gemini_api_key or '').strip()),
                              bool((current_user.openai_api_key or '').strip()))

        if is_shared:
            source_book_id = original_book_id
            if shared_by_user_id:
                try:
                    async with _global_session_factory() as global_db:
                        o_res = await global_db.execute(
                            select(User).where(
                                or_(
                                    User.id == shared_by_user_id,
                                    func.lower(User.id) == func.lower(str(shared_by_user_id).strip()),
                                    User.username == getattr(book, 'owner_username', None)
                                )
                            )
                        )
                        owner_user = o_res.scalar_one_or_none()
                except Exception as ge:
                    print(f"[API] Error buscando owner_user en global_db: {ge}")

            try:
                async for owner_db in get_user_db(shared_by_user_id):
                    orig_res = await owner_db.execute(select(Book).where(Book.id == original_book_id))
                    loaded_orig = orig_res.scalar_one_or_none()
                    if loaded_orig:
                        source_book = loaded_orig

                    if type == "synopsis":
                        text_to_speak = source_book.synopsis or book.synopsis or ""
                    elif type == "global_summary":
                        text_to_speak = source_book.global_summary or book.global_summary or ""
                    elif type == "author":
                        text_to_speak = source_book.author_bio or book.author_bio or ""
                    elif type == "mindmap":
                        text_to_speak = _mindmap_text(source_book.mindmap_data or book.mindmap_data, book.title)
                    elif type == "chapter":
                        if not chapter_id:
                            raise HTTPException(400, "chapter_id is required for type=chapter")
                        clean_ch_id = str(chapter_id).strip()
                        chapter = None
                        # Búsqueda en BD del propietario
                        ch_res = await owner_db.execute(
                            select(Chapter).where(
                                or_(
                                    Chapter.id == clean_ch_id,
                                    func.lower(Chapter.id) == func.lower(clean_ch_id),
                                    func.lower(Chapter.title) == func.lower(clean_ch_id)
                                )
                            )
                        )
                        chapter = ch_res.scalar_one_or_none()
                        if not chapter and clean_ch_id.isdigit():
                            ch_order = await owner_db.execute(
                                select(Chapter).where(Chapter.book_id == original_book_id, Chapter.order == int(clean_ch_id))
                            )
                            chapter = ch_order.scalar_one_or_none()
                        if not chapter:
                            all_ch = await owner_db.execute(select(Chapter).where(Chapter.book_id == original_book_id))
                            for c in all_ch.scalars().all():
                                if str(c.id).strip().lower() == clean_ch_id.lower() or c.title.strip().lower() == clean_ch_id.lower():
                                    chapter = c
                                    break
                        if not chapter:
                            # Fallback a BD local
                            ch_loc = await db.execute(
                                select(Chapter).where(
                                    or_(
                                        Chapter.id == clean_ch_id,
                                        func.lower(Chapter.id) == func.lower(clean_ch_id),
                                        func.lower(Chapter.title) == func.lower(clean_ch_id)
                                    )
                                )
                            )
                            chapter = ch_loc.scalar_one_or_none()

                        if not chapter:
                            raise HTTPException(404, "Chapter not found")

                        summary_text = chapter.summary
                        if not summary_text:
                            raw = getattr(chapter, 'raw_text', '') or ''
                            summary_text = raw[:1500] if raw else "Sin resumen disponible."
                        text_to_speak = f"{chapter.title}. {summary_text}"
                        if chapter.key_events:
                            try:
                                import json
                                events = json.loads(chapter.key_events) if isinstance(chapter.key_events, str) else chapter.key_events
                                if events and isinstance(events, list):
                                    str_events = [str(e) for e in events if e]
                                    if str_events:
                                        pass  # los hechos clave ya no se leen: el resumen los cuenta (y sale en la vista Breve)
                            except Exception:
                                pass

                    elif type == "character":
                        if not character_id:
                            raise HTTPException(400, "character_id is required for type=character")
                        clean_char_id = str(character_id).strip()
                        character = None
                        char_res = await owner_db.execute(
                            select(Character).where(
                                or_(
                                    Character.id == clean_char_id,
                                    func.lower(Character.id) == func.lower(clean_char_id),
                                    func.lower(Character.name) == func.lower(clean_char_id)
                                )
                            )
                        )
                        character = char_res.scalar_one_or_none()
                        if not character:
                            all_chars = await owner_db.execute(select(Character).where(Character.book_id == original_book_id))
                            for c in all_chars.scalars().all():
                                if str(c.id).strip().lower() == clean_char_id.lower() or c.name.strip().lower() == clean_char_id.lower():
                                    character = c
                                    break
                        if not character:
                            char_loc = await db.execute(
                                select(Character).where(
                                    or_(
                                        Character.id == clean_char_id,
                                        func.lower(Character.id) == func.lower(clean_char_id),
                                        func.lower(Character.name) == func.lower(clean_char_id)
                                    )
                                )
                            )
                            character = char_loc.scalar_one_or_none()

                        if not character:
                            raise HTTPException(404, "Character not found")

                        desc = character.description or ''
                        text_to_speak = f"Personaje: {character.name}."
                        if character.role:
                            text_to_speak += f" {character.role}."
                        if desc:
                            text_to_speak += f" {desc}."
                        if character.personality:
                            text_to_speak += f" Personalidad: {character.personality}."
                        if character.arc:
                            text_to_speak += f" Evolución: {character.arc}."
                    break
            except HTTPException:
                raise
            except Exception as e:
                print(f"[API ERROR] get_tts_audio owner_db error: {e}")
        else:
            if type == "synopsis":
                text_to_speak = source_book.synopsis or ""
            elif type == "global_summary":
                text_to_speak = source_book.global_summary or ""
            elif type == "author":
                text_to_speak = source_book.author_bio or ""
            elif type == "mindmap":
                text_to_speak = _mindmap_text(source_book.mindmap_data, source_book.title)
            elif type == "chapter":
                if not chapter_id:
                    raise HTTPException(400, "chapter_id is required for type=chapter")
                clean_ch_id = str(chapter_id).strip()
                ch_res = await db.execute(
                    select(Chapter).where(
                        or_(
                            Chapter.id == clean_ch_id,
                            func.lower(Chapter.id) == func.lower(clean_ch_id),
                            func.lower(Chapter.title) == func.lower(clean_ch_id)
                        )
                    )
                )
                chapter = ch_res.scalar_one_or_none()
                if not chapter and clean_ch_id.isdigit():
                    ch_order = await db.execute(
                        select(Chapter).where(
                            or_(Chapter.book_id == book.id, Chapter.book_id == source_book_id),
                            Chapter.order == int(clean_ch_id)
                        )
                    )
                    chapter = ch_order.scalar_one_or_none()
                if not chapter:
                    all_ch = await db.execute(
                        select(Chapter).where(or_(Chapter.book_id == book.id, Chapter.book_id == source_book_id))
                    )
                    for c in all_ch.scalars().all():
                        if str(c.id).strip().lower() == clean_ch_id.lower() or c.title.strip().lower() == clean_ch_id.lower():
                            chapter = c
                            break
                if not chapter:
                    raise HTTPException(404, "Chapter not found")

                summary_text = chapter.summary
                if not summary_text:
                    raw = getattr(chapter, 'raw_text', '') or ''
                    summary_text = raw[:1500] if raw else "Sin resumen disponible."
                text_to_speak = f"{chapter.title}. {summary_text}"
                if chapter.key_events:
                    try:
                        import json
                        events = json.loads(chapter.key_events) if isinstance(chapter.key_events, str) else chapter.key_events
                        if events and isinstance(events, list):
                            str_events = [str(e) for e in events if e]
                            if str_events:
                                pass  # los hechos clave ya no se leen: el resumen los cuenta (y sale en la vista Breve)
                    except Exception:
                        pass
            elif type == "character":
                if not character_id:
                    raise HTTPException(400, "character_id is required for type=character")
                clean_char_id = str(character_id).strip()
                char_res = await db.execute(
                    select(Character).where(
                        or_(
                            Character.id == clean_char_id,
                            func.lower(Character.id) == func.lower(clean_char_id),
                            func.lower(Character.name) == func.lower(clean_char_id)
                        )
                    )
                )
                character = char_res.scalar_one_or_none()
                if not character:
                    all_chars = await db.execute(
                        select(Character).where(or_(Character.book_id == book.id, Character.book_id == source_book_id))
                    )
                    for c in all_chars.scalars().all():
                        if str(c.id).strip().lower() == clean_char_id.lower() or c.name.strip().lower() == clean_char_id.lower():
                            character = c
                            break
                if not character:
                    raise HTTPException(404, "Character not found")

                desc = character.description or ''
                text_to_speak = f"Personaje: {character.name}."
                if character.role:
                    text_to_speak += f" {character.role}."
                if desc:
                    text_to_speak += f" {desc}."
                if character.personality:
                    text_to_speak += f" Personalidad: {character.personality}."
                if character.arc:
                    text_to_speak += f" Evolución: {character.arc}."

        clean_ch_id = str(chapter_id).strip() if chapter_id else ""
        clean_char_id = str(character_id).strip() if character_id else ""
        raw_ch_id = str(chapter.id if chapter else clean_ch_id).strip()
        raw_char_id = str(character.id if character else clean_char_id).strip()
        safe_ch_id = re.sub(r'[^a-zA-Z0-9_\-]', '_', raw_ch_id)
        safe_char_id = re.sub(r'[^a-zA-Z0-9_\-]', '_', raw_char_id)
        safe_source_id = re.sub(r'[^a-zA-Z0-9_\-]', '_', str(source_book_id).strip())

        # Claves de voz: las del propio usuario y, si el libro es compartido, las del propietario (nunca las del servidor)
        def _is_sk(k):
            return bool(k and isinstance(k, str) and (k.strip().startswith("sk-") or len(k.strip()) > 20))
        gemini_key = next((c.strip() for c in (
            current_user.gemini_api_key if _is_sk(current_user.gemini_api_key) else None,
            owner_user.gemini_api_key if owner_user and _is_sk(owner_user.gemini_api_key) else None) if c), None)
        openai_key = next((c.strip() for c in (
            current_user.openai_api_key if _is_sk(current_user.openai_api_key) else None,
            owner_user.openai_api_key if owner_user and _is_sk(owner_user.openai_api_key) else None) if c), None)
        voice = resolve_voice(voice, bool(gemini_key), bool(openai_key))

        if type == "synopsis":
            cache_filename = f"tts_{safe_source_id}_synopsis_{voice}"
        elif type == "global_summary":
            cache_filename = f"tts_{safe_source_id}_global_summary_{voice}"
        elif type == "author":
            cache_filename = f"tts_{safe_source_id}_author_{voice}"
        elif type == "mindmap":
            cache_filename = f"tts_{safe_source_id}_mindmap_{voice}"
        elif type == "chapter":
            cache_filename = f"tts_{safe_source_id}_chapter_{safe_ch_id}_{voice}"
        elif type == "character":
            cache_filename = f"tts_{safe_source_id}_character_{safe_char_id}_{voice}"
        else:
            raise HTTPException(400, "Invalid type")

        if not text_to_speak.strip():
            raise HTTPException(400, "No content to read")

        # Caché coherente: el nombre lleva la huella del texto que se lee. Si el resumen, la ficha… cambian, la huella cambia y el audio
        # antiguo deja de servirse solo (se genera uno nuevo y se borran los viejos); no hace falta acordarse de invalidar nada.
        import hashlib
        texto_h = hashlib.sha1(text_to_speak.strip().encode("utf-8")).hexdigest()[:8]
        cache_base = cache_filename[:-len(voice)].rstrip("_")
        cache_filename = f"{cache_base}_{voice}_{texto_h}"

        # 4. Comprobar cache exhaustivamente
        user_audio_dir = os.path.join(settings.AUDIO_DIR, current_user.id)
        os.makedirs(user_audio_dir, exist_ok=True)

        search_dirs = [
            user_audio_dir,
            os.path.join(settings.AUDIO_DIR, current_user.id.lower()),
            settings.AUDIO_DIR,
        ]
        if is_shared and shared_by_user_id:
            search_dirs.extend([
                os.path.join(settings.AUDIO_DIR, str(shared_by_user_id)),
                os.path.join(settings.AUDIO_DIR, str(shared_by_user_id).lower()),
            ])

        cached_file_found = None
        # A. Coincidencia exacta con la voz seleccionada
        for s_dir in search_dirs:
            if not os.path.exists(s_dir):
                continue
            exact_p = os.path.join(s_dir, f"{cache_filename}.mp3")
            if os.path.exists(exact_p) and os.path.getsize(exact_p) > 1000:
                cached_file_found = exact_p
                break

        # B. Audio de otra voz: SOLO si no hay clave para generarlo con la voz elegida (p. ej. libro compartido sin
        #    claves propias). Con clave se genera con la voz elegida, para que todo suene con la misma voz.
        from app.services.tts_service import engine_for as _engine_for
        sin_clave = not (gemini_key if _engine_for(voice) == "gemini" else openai_key)
        if not cached_file_found and sin_clave:
            patterns = [f"tts_{safe_source_id}_{type}"]
            if type == "chapter":
                patterns = [
                    f"tts_{safe_source_id}_chapter_{safe_ch_id}",
                ]
            elif type == "character":
                patterns = [
                    f"tts_{safe_source_id}_character_{safe_char_id}",
                ]

            for s_dir in search_dirs:
                if not os.path.exists(s_dir):
                    continue
                for pat in patterns:
                    matches = glob.glob(os.path.join(s_dir, f"{pat}*_{texto_h}.mp3"))
                    for m in matches:
                        if os.path.getsize(m) > 1000:
                            cached_file_found = m
                            break
                    if cached_file_found:
                        break
                if cached_file_found:
                    break

        # C. Búsqueda recursiva en AUDIO_DIR si es compartido
        if not cached_file_found and is_shared and sin_clave:
            patterns = [f"tts_{safe_source_id}_{type}"]
            if type == "chapter":
                patterns = [
                    f"tts_{safe_source_id}_chapter_{safe_ch_id}",
                ]
            elif type == "character":
                patterns = [
                    f"tts_{safe_source_id}_character_{safe_char_id}",
                ]
            for pat in patterns:
                matches = glob.glob(os.path.join(settings.AUDIO_DIR, "**", f"{pat}*_{texto_h}.mp3"), recursive=True)
                for m in matches:
                    if os.path.getsize(m) > 1000:
                        cached_file_found = m
                        break
                if cached_file_found:
                    break

        if cached_file_found:
            print(f"[API] get_tts_audio: Audio en caché encontrado: {cached_file_found}")
            return FileResponse(
                cached_file_found,
                media_type="audio/mpeg",
                headers={
                    "Cache-Control": "private, max-age=86400",
                    "Accept-Ranges": "bytes"
                }
            )

        # 5. Si no existe audio en caché, se debe sintetizar a disco y servir vía FileResponse (soporte completo de Range y Content-Length)
        from app.services.tts_service import engine_for, TTSQuotaError
        engine = engine_for(voice)
        if not (gemini_key if engine == "gemini" else openai_key):
            print(f"[API] get_tts_audio: No hay clave de {engine} para {cache_filename}")
            if engine == "gemini":
                detalle = ("No hay audio generado para este apartado y ni tú ni el propietario del libro tenéis una clave de Gemini. "
                           "Añádela en Ajustes → Inteligencia artificial.")
            else:
                detalle = ("No hay audio generado para este apartado y ni tú ni el propietario del libro tenéis una clave de OpenAI. "
                           "Añádela en Ajustes → Inteligencia artificial, o elige una voz de Gemini (gratis con tu clave de Gemini).")
            raise HTTPException(400, detalle)

        final_path = os.path.join(user_audio_dir, f"{cache_filename}.mp3")

        # Concurrency Lock: evita sintetizar dos veces el mismo audio si el cliente manda requests paralelos (ej. Safari Range)
        lock = await _get_tts_lock(cache_filename)
        async with lock:
            if os.path.exists(final_path) and os.path.getsize(final_path) > 1000:
                return FileResponse(
                    final_path,
                    media_type="audio/mpeg",
                    headers={
                        "Cache-Control": "private, max-age=86400",
                        "Accept-Ranges": "bytes"
                    }
                )

            from app.services.tts_service import (synthesize_text, edge_fallback_voice, tts_block,
                                                  tts_blocked_until, TTSQuotaError)
            fallback_msg = None
            usar_edge = engine != "edge" and bool(tts_blocked_until(engine))
            if usar_edge:
                fallback_msg = f"Cuota de voz de {engine.title()} agotada: suena la voz de Microsoft."
            else:
                temp_path = f"{final_path}.{uuid.uuid4().hex[:8]}.tmp"
                try:
                    print(f"[API] get_tts_audio: Sintetizando {cache_filename} con {engine} ({voice})...")
                    await synthesize_text(text_to_speak, temp_path, api_keys={"openai": openai_key, "gemini": gemini_key}, voice=voice)
                    if os.path.exists(temp_path) and os.path.getsize(temp_path) > 1000:
                        if os.path.exists(final_path):
                            try:
                                os.remove(final_path)
                            except Exception:
                                pass
                        os.replace(temp_path, final_path)
                        print(f"[API] get_tts_audio: Generado exitosamente {final_path} ({os.path.getsize(final_path)} bytes)")
                        # El texto cambió: se borran los audios antiguos de este apartado y voz (otra huella o sin huella)
                        for viejo in glob.glob(os.path.join(user_audio_dir, f"{cache_base}_{voice}*.mp3")):
                            if viejo != final_path:
                                try:
                                    os.remove(viejo)
                                except Exception:
                                    pass
                    else:
                        raise RuntimeError(f"El archivo generado para {cache_filename} está vacío o es inválido")
                except Exception as e:
                    if os.path.exists(temp_path):
                        try:
                            os.remove(temp_path)
                        except Exception:
                            pass
                    if engine == "edge":
                        raise HTTPException(500, f"Error al generar síntesis de voz: {e}")
                    # Sin cuota (o sin respuesta) del motor elegido: reserva con la voz de Microsoft, que no usa cuota
                    if isinstance(e, TTSQuotaError):
                        tts_block(engine)
                    print(f"[API TTS] {engine} falló ({e}); se usa la voz de Microsoft")
                    usar_edge = True
                    fallback_msg = (f"Cuota de voz de {engine.title()} agotada: suena la voz de Microsoft."
                                    if isinstance(e, TTSQuotaError) else
                                    f"{engine.title()} no respondió: suena la voz de Microsoft.")

            if usar_edge:
                edge_voice = edge_fallback_voice(voice)
                final_path = os.path.join(user_audio_dir, f"{cache_base}_{edge_voice}_{texto_h}.mp3")
                if not (os.path.exists(final_path) and os.path.getsize(final_path) > 1000):
                    temp_path = f"{final_path}.{uuid.uuid4().hex[:8]}.tmp"
                    try:
                        await synthesize_text(text_to_speak, temp_path, api_keys={}, voice=edge_voice)
                        os.replace(temp_path, final_path)
                    except Exception as e:
                        if os.path.exists(temp_path):
                            try:
                                os.remove(temp_path)
                            except Exception:
                                pass
                        raise HTTPException(429 if fallback_msg and "Cuota" in fallback_msg else 500,
                                            f"No se pudo generar el audio ({fallback_msg or ''} Microsoft: {e})")

        if not os.path.exists(final_path) or os.path.getsize(final_path) < 1000:
            raise HTTPException(500, "Error: No se pudo generar el archivo de audio con contenido válido")

        hdrs = {"Cache-Control": "private, max-age=86400", "Accept-Ranges": "bytes"}
        if fallback_msg:
            hdrs["X-TTS-Fallback"] = "edge"
        return FileResponse(final_path, media_type="audio/mpeg", headers=hdrs)



# ── Descarga del archivo original ────────────────────────────

@router.get("/{book_id}/download")
async def download_book_file(
    book_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Book).where(Book.id == book_id))
    book = result.scalar_one_or_none()
    if not book:
        raise HTTPException(404, "Book not found")
    if not book.file_path or not os.path.exists(book.file_path):
        raise HTTPException(404, "File not available")

    filename   = f"{book.title}.{book.file_type or 'pdf'}".replace("/", "_")
    media_type = "application/epub+zip" if book.file_type == "epub" else "application/pdf"
    return FileResponse(book.file_path, media_type=media_type, filename=filename)


# ── Fusionar autores ──────────────────────────────────────────

@router.post("/authors/merge")
async def merge_authors(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    body   = await request.json()
    source = body.get("source", "").strip()
    target = body.get("target", "").strip()
    if not source or not target:
        raise HTTPException(400, "source y target son obligatorios")
    if source == target:
        raise HTTPException(400, "source y target deben ser distintos")

    result = await db.execute(select(Book).where(Book.author == source))
    books  = result.scalars().all()
    if not books:
        raise HTTPException(404, f"No se encontraron libros para '{source}'")

    target_result = await db.execute(select(Book).where(Book.author == target).limit(1))
    target_book   = target_result.scalar_one_or_none()

    for book in books:
        book.author = target
        if target_book and not target_book.author_bio and book.author_bio:
            target_book.author_bio = book.author_bio
        if target_book and not target_book.author_bibliography and book.author_bibliography:
            target_book.author_bibliography = book.author_bibliography

    await db.commit()

    all_target  = await db.execute(select(Book).where(Book.author == target))
    merged_books = all_target.scalars().all()
    bio    = next((b.author_bio         for b in merged_books if b.author_bio),         None)
    biblio = next((b.author_bibliography for b in merged_books if b.author_bibliography), None)
    for b in merged_books:
        if bio    and not b.author_bio:         b.author_bio = bio
        if biblio and not b.author_bibliography: b.author_bibliography = biblio
    await db.commit()

    return {"merged": len(books), "target": target}


# ── Deduplicar globalmente (libros + autores) ─────────────────

@router.post("/authors/dedup-all")
async def dedup_all(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    import re
    from sqlalchemy import func as sqlfunc

    authors_result = await db.execute(
        select(Book.author).where(Book.author.isnot(None)).group_by(Book.author)
    )
    all_authors = [r.author for r in authors_result.all()]
    books_deleted = 0

    for author_name in all_authors:
        result = await db.execute(
            select(Book).where(Book.author == author_name)
            .order_by(Book.phase3_done.desc(), Book.status)
        )
        books        = result.scalars().all()
        seen_isbns   = {}
        seen_titles  = {}
        for book in books:
            isbn_key  = book.isbn.strip() if book.isbn else None
            title_key = (book.title or "").lower().strip()
            if isbn_key and isbn_key in seen_isbns:
                if not book.phase3_done and book.status not in ("complete", "analyzed"):
                    await db.delete(book); books_deleted += 1; continue
            if not isbn_key and title_key in seen_titles:
                if not book.phase3_done and book.status not in ("complete", "analyzed"):
                    await db.delete(book); books_deleted += 1; continue
            if isbn_key:
                seen_isbns[isbn_key] = book.id
            seen_titles[title_key] = book.id

    await db.commit()

    def normalize(name: str) -> frozenset:
        stop  = {'i', 'y', 'de', 'del', 'la', 'el', 'von', 'van', 'di', 'da', 'du', 'le'}
        clean = re.sub(r'[^\w\s]', ' ', name.strip(), flags=re.UNICODE)
        return frozenset(w.lower() for w in clean.split() if w.lower() not in stop and len(w) > 1)

    counts_result = await db.execute(
        select(Book.author, sqlfunc.count(Book.id).label("cnt"))
        .where(Book.author.isnot(None))
        .group_by(Book.author)
    )
    author_counts = {r.author: r.cnt for r in counts_result.all()}
    author_names  = list(author_counts.keys())
    merged        = {}
    authors_merged = 0

    for i, a in enumerate(author_names):
        if a in merged: continue
        wa = normalize(a)
        if not wa: continue
        for b in author_names[i+1:]:
            if b in merged: continue
            wb = normalize(b)
            if not wb: continue
            common  = wa & wb
            jaccard = len(common) / len(wa | wb) if (wa | wb) else 0
            min_c   = 1 if (len(wa) == 1 and len(wb) == 1) else 2
            if len(common) >= min_c and jaccard >= 0.4:
                cnt_a = author_counts.get(a, 0)
                cnt_b = author_counts.get(b, 0)
                canonical, redundant = (a, b) if cnt_a >= cnt_b else (b, a)
                merged[redundant] = canonical
                red_result = await db.execute(select(Book).where(Book.author == redundant))
                can_result = await db.execute(select(Book).where(Book.author == canonical).limit(1))
                can_book   = can_result.scalar_one_or_none()
                bio    = can_book.author_bio         if can_book else None
                biblio = can_book.author_bibliography if can_book else None
                for bk in red_result.scalars().all():
                    bk.author = canonical
                    if bio    and not bk.author_bio:         bk.author_bio = bio
                    if biblio and not bk.author_bibliography: bk.author_bibliography = biblio
                authors_merged += 1

    await db.commit()
    return {"books_deleted": books_deleted, "authors_merged": authors_merged}


# ── Deduplicar libros de un autor ────────────────────────────

@router.post("/authors/dedup-books")
async def dedup_author_books(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    body        = await request.json()
    author_name = body.get("author", "").strip()
    if not author_name:
        raise HTTPException(400, "author requerido")

    result = await db.execute(
        select(Book).where(Book.author == author_name).order_by(Book.phase3_done.desc(), Book.status)
    )
    books       = result.scalars().all()
    seen_isbns  = {}
    seen_titles = {}
    to_delete   = []

    for book in books:
        isbn_key  = book.isbn.strip() if book.isbn else None
        title_key = (book.title or "").lower().strip()
        if isbn_key:
            if isbn_key in seen_isbns:
                to_delete.append(book); continue
            seen_isbns[isbn_key] = book.id
        if title_key in seen_titles:
            to_delete.append(book); continue
        seen_titles[title_key] = book.id

    deleted = 0
    for book in to_delete:
        if not book.phase3_done and book.status not in ("complete", "analyzed"):
            await db.delete(book)
            deleted += 1

    await db.commit()
    return {"deleted": deleted, "author": author_name}


# ── Listar autores ────────────────────────────────────────────

@router.get("/authors/list")
async def list_authors(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    analyzed_subq = (
        select(Book.author)
        .where(Book.phase3_done == True, Book.author.isnot(None))
        .distinct()
        .subquery()
    )
    result = await db.execute(
        select(Book.author, Book.author_bio,
               Book.id, Book.title, Book.cover_local, Book.cover_url, Book.year, Book.status,
               Book.phase3_done, Book.isbn, Book.synopsis, Book.author_photo, Book.author_years, Book.language)
        .where(
            Book.author.isnot(None),
            Book.author.in_(select(analyzed_subq.c.author))
        )
        .order_by(Book.author, Book.phase3_done.desc(), Book.status)
    )
    rows = result.all()

    # La bibliografía está copiada en cada libro del autor: se lee una sola por autor (leerlas todas tardaba muchísimo)
    una_por_autor = (
        select(func.min(Book.id))
        .where(Book.author_bibliography.isnot(None), func.length(Book.author_bibliography) > 4)
        .group_by(Book.author)
    )
    bibliografias = dict((await db.execute(
        select(Book.author, Book.author_bibliography).where(Book.id.in_(una_por_autor))
    )).all())

    authors: dict = {}
    for row in rows:
        author = row.author
        if not author:
            continue
        if author not in authors:
            authors[author] = {
                "name": author, "bio": None, "photo": None, "years": None, "bibliography": [],
                "books": [], "_seen_isbns": set(), "_seen_titles": set(),
            }

        if not authors[author]["bio"] and row.author_bio:
            authors[author]["bio"] = row.author_bio
        if not authors[author]["photo"] and row.author_photo:
            authors[author]["photo"] = row.author_photo
        if not authors[author]["years"] and row.author_years:
            authors[author]["years"] = row.author_years

        if not authors[author]["bibliography"] and bibliografias.get(author):
            raw_biblio = bibliografias[author]
            biblio = []
            for item in raw_biblio:
                if isinstance(item, str):
                    biblio.append({"title": item, "isbn": None, "year": None,
                                   "cover_url": None, "synopsis": None})
                elif isinstance(item, dict):
                    biblio.append({
                        "title":     item.get("title", ""),
                        "isbn":      item.get("isbn"),
                        "year":      item.get("year"),
                        "cover_url": item.get("cover_url"),
                        "synopsis":  item.get("synopsis"),
                        # Para unir ediciones y traducciones con los libros de la biblioteca y separar las de otro idioma
                        "aliases":   item.get("aliases") or [],
                        "isbns":     item.get("isbns") or [],
                        "foreign":   bool(item.get("foreign")),
                        "edlang":    item.get("edlang") or "",
                        "descartada": bool(item.get("descartada")),
                    })
            # Ordenar: más recientes primero
            biblio.sort(key=lambda x: x.get("year") or 0, reverse=True)
            authors[author]["bibliography"] = biblio

        isbn_key  = row.isbn.strip() if row.isbn else None
        title_key = (row.title or "").lower().strip()
        seen_isbns  = authors[author]["_seen_isbns"]
        seen_titles = authors[author]["_seen_titles"]

        if isbn_key and isbn_key in seen_isbns:
            continue
        if not isbn_key and title_key in seen_titles:
            continue

        if isbn_key:
            seen_isbns.add(isbn_key)
        seen_titles.add(title_key)

        authors[author]["books"].append({
            "id":         row.id,
            "title":      row.title,
            "cover_local": row.cover_local,
            "cover_url":  row.cover_url,
            "year":       row.year,
            "status":     row.status,
            "phase3_done": row.phase3_done,
            "isbn":       row.isbn,
            "synopsis":   row.synopsis,
            "language":   row.language,
        })

    for author_data in authors.values():
        author_data.pop("_seen_isbns", None)
        author_data.pop("_seen_titles", None)
        # Libros ordenados por año: más recientes primero
        author_data["books"].sort(key=lambda b: (b.get("year") or 0), reverse=True)

    return list(authors.values())


# ── Borrar autor ──────────────────────────────────────────────

@router.delete("/authors/delete")
async def delete_author(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    body        = await request.json()
    author_name = body.get("author", "").strip()
    if not author_name:
        raise HTTPException(400, "author requerido")

    # Si hay libros analizados, no permitimos borrar el autor globalmente (medida de seguridad)
    analyzed = await db.execute(
        select(Book).where(Book.author == author_name, Book.phase3_done == True)
    )
    if analyzed.first():
        raise HTTPException(400, "No se puede borrar un autor con libros analizados")

    result = await db.execute(select(Book).where(Book.author == author_name))
    books  = result.scalars().all()

    from sqlalchemy import delete
    from app.models.book import Chapter, Character, AnalysisJob, ChatMessage

    deleted_books = 0
    for book in books:
        book_id = book.id
        
        # Borrar archivos físicos
        if book.file_path and os.path.exists(book.file_path):
            try: os.remove(book.file_path)
            except: pass
        if book.cover_local and os.path.exists(book.cover_local):
            try: os.remove(book.cover_local)
            except: pass
        if book.podcast_audio_path and os.path.exists(book.podcast_audio_path):
            try: os.remove(book.podcast_audio_path)
            except: pass

        # Borrar registros relacionados
        await db.execute(delete(Chapter).where(Chapter.book_id == book_id))
        await db.execute(delete(Character).where(Character.book_id == book_id))
        await db.execute(delete(AnalysisJob).where(AnalysisJob.book_id == book_id))
        await db.execute(delete(ChatMessage).where(ChatMessage.book_id == book_id))
        
        await db.delete(book)
        deleted_books += 1

    await db.commit()
    return {"ok": True, "author": author_name, "deleted_books": deleted_books}


# ── Reidentificar autor ───────────────────────────────────────

@router.post("/authors/reidentify")
async def reidentify_author(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    body        = await request.json()
    author_name = body.get("author")
    if not author_name:
        raise HTTPException(400, "author required")

    result = await db.execute(select(Book).where(Book.author == author_name))
    books  = result.scalars().all()
    if not books:
        raise HTTPException(404, "Author not found")

    from app.workers.tasks import reidentify_author_task
    task = reidentify_author_task.delay(current_user.id, author_name)
    return {"task_id": task.id, "status": "processing"}


# ── Estado de tarea Celery ────────────────────────────────────

@router.get("/tasks/{task_id}/status")
async def get_task_status(
    task_id: str,
    current_user: User = Depends(get_current_user),
):
    from app.workers.celery_app import celery_app
    result = celery_app.AsyncResult(task_id)
    state  = result.state
    return {
        "task_id": task_id,
        "state":   state,
        "done":    state in ("SUCCESS", "FAILURE"),
        "success": state == "SUCCESS",
    }


# ── Reidentificar libro individual ────────────────────────────

@router.post("/{book_id}/reidentify-book")
async def reidentify_book(
    book_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Book).where(Book.id == book_id))
    book = result.scalar_one_or_none()
    if not book:
        raise HTTPException(404, "Book not found")

    book.status      = "shell"
    book.phase1_done = False
    await db.commit()

    from app.workers.tasks import fetch_shell_metadata
    fetch_shell_metadata.delay(current_user.id, book_id)
    return {"status": "updating"}


# ── Reanalizar personajes ─────────────────────────────────────

@router.post("/{book_id}/reanalyze-characters")
async def reanalyze_characters(
    book_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Book).where(Book.id == book_id))
    book = result.scalar_one_or_none()
    if not book:
        raise HTTPException(404, "Book not found")
    if getattr(book, 'shared_by_user_id', None) is not None:
        raise HTTPException(400, "Operación no permitida en libros compartidos")
    if not book.phase3_done:
        raise HTTPException(400, "Book must complete Phase 3 first")

    # Mark characters for re-analysis
    await db.execute(delete(Character).where(Character.book_id == book_id))
    # Invalidar cache de audio TTS de los personajes de este libro
    try:
        import glob
        user_dir = os.path.join(settings.AUDIO_DIR, current_user.id)
        if os.path.exists(user_dir):
            for p in glob.glob(os.path.join(user_dir, f"tts_{book_id}_character_*.mp3")):
                try: os.remove(p)
                except: pass
    except Exception as e:
        print(f"Error removing cached character TTS files: {e}")
    book.phase3_done = False
    book.status = "queued"
    await db.commit()

    from app.workers.queue_manager import enqueue as q_enqueue
    q_enqueue(current_user.id, book_id, book.title, phases=["4"], force=True)
    return {"status": "reanalyzing"}


# ── Limpiar trabajos huérfanos ────────────────────────────────

@router.post("/{book_id}/clear-jobs")
async def clear_book_jobs(
    book_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await db.execute(delete(AnalysisJob).where(AnalysisJob.book_id == book_id))
    await db.commit()
    return {"status": "cleared"}


# ── Cancelar proceso ──────────────────────────────────────────

@router.post("/{book_id}/cancel")
async def cancel_analysis(
    book_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.workers.celery_app import celery_app
    
    # 1. Buscar trabajos activos
    result = await db.execute(
        select(AnalysisJob).where(
            AnalysisJob.book_id == book_id,
            AnalysisJob.status == "processing"
        )
    )
    jobs = result.scalars().all()
    
    # 2. Revocar en Celery
    for job in jobs:
        if job.celery_task_id:
            celery_app.control.revoke(job.celery_task_id, terminate=True)
        job.status = "failed"
        job.detail = "Cancelado por el usuario"
        
    # 3. Resetear libro
    book_res = await db.execute(select(Book).where(Book.id == book_id))
    book = book_res.scalar_one_or_none()
    if book:
        book.status = "idle"
        
    await db.commit()
    return {"status": "cancelled"}
