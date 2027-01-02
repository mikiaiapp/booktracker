"""
BookTracker — Queue Manager
===========================
Garantiza que la IA trabaja en un solo libro a la vez por usuario.
Permite encolar múltiples libros, pausar, reanudar y cancelar.

Estructura en Redis:
  btq:{uid}:queue          → List  [{"book_id","phases","title","ts"}, …]
  btq:{uid}:active         → String  book_id en proceso (vacío = libre)
  btq:{uid}:paused         → String  "1" si pausada
  btq:{uid}:info:{book_id} → Hash   {title, phase, pct, msg, ts}
"""

import json
import time


# ── cliente Redis (síncrono, usado desde workers Celery) ──────────────────────

def _r():
    import redis as _redis
    from app.core.config import settings
    return _redis.from_url(settings.REDIS_URL, decode_responses=True)


def _qk(uid):  return f"btq:{uid}:queue"
def _ak(uid):  return f"btq:{uid}:active"
def _pk(uid):  return f"btq:{uid}:paused"
def _ik(uid, bid): return f"btq:{uid}:info:{bid}"


# ── API pública ───────────────────────────────────────────────────────────────

def enqueue(uid: str, book_id: str, title: str = "", phases: list = None, force: bool = False) -> int:
    """
    Añade libro a la cola si no está ya (ni en cola ni activo).
    Dispara _pump si no hay activo y no está pausada.
    Devuelve posición en cola (0 = siguiente).
    """
    if phases is None:
        phases = ["1", "2", "3", "4", "podcast"]

    r = _r()
    qk = _qk(uid)
    clear_tries(uid, book_id)

    # ¿Ya activo?
    if r.get(_ak(uid)) == book_id and not force:
        return -1  # ya procesándose
    
    # Solo se libera el hueco si el activo es ESTE mismo libro (reentrada). Si hay otro trabajando, este espera su turno:
    # antes, forzar un libro soltaba el hueco del que estaba activo y la cola «olvidaba» los anteriores.
    if force and r.get(_ak(uid)) == book_id:
        r.delete(_ak(uid))

    # ¿Ya en cola?
    raw = r.lrange(qk, 0, -1)
    for i, x in enumerate(raw):
        try:
            e = json.loads(x)
            if e.get("book_id") == book_id:
                return i
        except Exception:
            pass

    entry = json.dumps({"book_id": book_id, "phases": phases, "force": force,
                        "title": title, "ts": time.time()})
    r.rpush(qk, entry)
    pos = r.llen(qk) - 1

    _set_info(uid, book_id, "queued", 0, f"En cola — posición {pos + 1}", title, model="")
    _pump(uid)
    return pos


# ── Trabajos sueltos (pasadas de autores, completado…) ────────────────────────
# No son libros de la cola: su estado se guarda aquí para mostrarlo en Ajustes → Trabajos y para retomarlos tras un reinicio.

def job_set(uid: str, name: str, estado: str, detalle: str = "", **extra):
    """estado: «en cola» · «ejecutando» · «esperando cuota» · «terminado»."""
    prev = job_get(uid, name) or {}
    d = {"estado": estado, "detalle": detalle, "ts": time.time(), "inicio": prev.get("inicio") if estado != "en cola" else time.time(), **extra}
    if estado == "ejecutando" and not d.get("inicio"):
        d["inicio"] = time.time()
    _r().set(f"btq:{uid}:job:{name}", json.dumps(d), ex=14 * 86400)
    # Avisos propios: cuota agotada, trabajo terminado y cuota de vuelta
    if estado == "esperando cuota":
        avisar_cuota_agotada(uid)
    elif estado == "terminado" and prev.get("estado") != "terminado":
        etiqueta = {"fix_authors": "Arreglo de autores", "fill_years": "Carátulas, sinopsis y años"}.get(name, name)
        _avisar("trabajo_terminado", uid, f"{etiqueta}: terminado", detalle)
        avisar_cuota_vuelta(uid)


def lanzar_pasadas_pendientes(uid: str):
    """Cuando la cola de libros queda vacía, lanza las pasadas de autores que cedieron el turno (son las lentas: van al final)."""
    try:
        r = _r()
        if not r.get(_pk(uid)) and (r.get(_ak(uid)) or r.llen(_qk(uid))):
            return
        if not r.set(f"btq:{uid}:lanzar_pasadas", "1", nx=True, ex=60):
            return
        from app.workers.tasks import fix_authors_task, fill_years_task
        fa, fy = job_get(uid, "fix_authors") or {}, job_get(uid, "fill_years") or {}
        esp_fa, esp_fy = bool(fa.get("espera_cola")), bool(fy.get("espera_cola"))
        if esp_fa:
            job_set(uid, "fix_authors", "en cola", "Lanzada: la cola de libros ha terminado", espera_cola=False)
            if esp_fy:
                job_set(uid, "fill_years", "en cola", "Se ejecuta al terminar el arreglo de autores", espera_cola=False)
            fix_authors_task.apply_async(args=[uid], link=fill_years_task.si(uid) if esp_fy else None)
        elif esp_fy:
            job_set(uid, "fill_years", "en cola", "Lanzada: la cola de libros ha terminado", espera_cola=False)
            fill_years_task.delay(uid)
    except Exception as e:
        print(f"[COLA] Pasadas pendientes: {type(e).__name__}")


def _avisar(evento: str, uid: str, titulo: str, cuerpo: str = ""):
    try:
        from app.services.notificar import notificar_fondo
        notificar_fondo(uid, evento, titulo, cuerpo)
    except Exception as e:
        print(f"[NOTIF] {type(e).__name__}")


def avisar_cuota_agotada(uid: str, reintento_ts: float = 0):
    """Una sola vez por episodio: mientras dure la falta de cuota no se repite."""
    if uid and _r().set(f"btq:{uid}:notif:cuota_off", "1", nx=True, ex=21600):
        cuando = f" Se reintenta hacia las {time.strftime('%H:%M', time.localtime(reintento_ts))}." if reintento_ts else ""
        _avisar("cuota_agotada", uid, "La IA se ha quedado sin cuota", "Los trabajos esperan y se retomarán solos." + cuando)


def avisar_cuota_vuelta(uid: str):
    """Solo si antes se avisó de que faltaba; se llama cuando el trabajo vuelve a avanzar de verdad."""
    if uid and _r().delete(f"btq:{uid}:notif:cuota_off"):
        _avisar("cuota_restablecida", uid, "La cuota de IA se ha restablecido", "Los trabajos pendientes se retoman.")


def job_get(uid: str, name: str):
    raw = _r().get(f"btq:{uid}:job:{name}")
    try:
        return json.loads(raw) if raw else None
    except Exception:
        return None


def jobs_all(uid: str) -> dict:
    r = _r()
    out = {}
    for k in r.keys(f"btq:{uid}:job:*"):
        d = job_get(uid, k.split(":job:", 1)[1])
        if d:
            out[k.split(":job:", 1)[1]] = d
    return out


def cuota_publicar(uid: str, hasta_ts: float):
    if uid:
        _r().set(f"btq:{uid}:cuota_ia", str(hasta_ts), ex=max(60, int(hasta_ts - time.time()) + 60))


def cuota_limpiar(uid: str):
    if uid:
        _r().delete(f"btq:{uid}:cuota_ia")


def cuota_hasta(uid: str) -> float:
    v = _r().get(f"btq:{uid}:cuota_ia")
    try:
        t = float(v) if v else 0.0
    except Exception:
        t = 0.0
    return t if t > time.time() else 0.0


def get_state(uid: str) -> dict:
    """Estado completo de la cola: activo, cola, pausado, info por libro."""
    r = _r()
    active = r.get(_ak(uid))
    paused = bool(r.get(_pk(uid)))
    raw = r.lrange(_qk(uid), 0, -1)
    queue = []
    for x in raw:
        try:
            queue.append(json.loads(x))
        except Exception:
            pass

    infos = {}
    keys = r.keys(f"btq:{uid}:info:*")
    for k in keys:
        bid = k.split(":")[-1]
        d = r.hgetall(k)
        if d:
            infos[bid] = d

    return {"paused": paused, "active": active, "queue": queue, "infos": infos, "now": time.time()}


def pause(uid: str):
    """Pausa la cola. El libro activo termina su fase actual, el siguiente no arranca."""
    _r().set(_pk(uid), "1")


def resume(uid: str):
    """Reanuda la cola y arranca el siguiente si no hay activo."""
    r = _r()
    r.delete(_pk(uid))
    _pump(uid)


def cancel(uid: str, book_id: str) -> str:
    """
    Elimina el libro de la cola o marca como cancelado si está activo.
    Retorna: 'removed' | 'cancelled' | 'not_found'
    """
    r = _r()
    qk = _qk(uid)

    # En cola → eliminar directamente
    raw = r.lrange(qk, 0, -1)
    for x in raw:
        try:
            e = json.loads(x)
            if e.get("book_id") == book_id:
                r.lrem(qk, 1, x)
                r.delete(_ik(uid, book_id))
                return "removed"
        except Exception:
            pass

    # Activo → marcar flag de aborto para el worker
    if r.get(_ak(uid)) == book_id:
        task_id = r.hget(_ik(uid, book_id), "task_id")
        if not task_id:
            r.delete(_ak(uid))
            r.delete(_ik(uid, book_id))
            _pump(uid)
            return "cancelled"
            
        try:
            _r().setex(f"btq:{uid}:cancel_flag:{book_id}", 3600, "1")
            return task_id
        except Exception:
            return "cancelled"

    return "not_found"


def cancel_all(uid: str):
    """Vacía la cola completa, cancela el libro activo y limpia TODO el rastro en Redis."""
    r = _r()
    # 1. Obtener task_id del activo antes de borrar todo
    active = r.get(_ak(uid))
    tid = None
    if active:
        tid = r.hget(_ik(uid, active), "task_id")

    # 2. Borrado masivo de todas las llaves asociadas al usuario
    keys = r.keys(f"btq:{uid}:*")
    if keys:
        print(f"[QUEUE] Borrando {len(keys)} llaves de Redis para usuario {uid}")
        r.delete(*keys)
    
    # 3. Asegurar limpieza de slots específicos (redundante pero seguro)
    r.delete(_qk(uid), _ak(uid), _pk(uid))
    
    return tid


def on_done(uid: str, book_id: str):
    """Llamar cuando un libro termina (éxito o error). Libera el slot y arranca el siguiente."""
    r = _r()
    if r.get(_ak(uid)) == book_id:
        r.delete(_ak(uid))
    r.delete(_ik(uid, book_id))
    _pump(uid)
    _avisar_fin(uid, book_id)


def _avisar_fin(uid: str, book_id: str):
    """Avisos propios (campana / webhook) al terminar un libro o vaciarse la cola; el usuario elige cuáles en Mi Perfil."""
    try:
        import asyncio
        import threading

        async def _run():
            from sqlalchemy import select
            from app.core.database import get_user_db
            from app.models.book import Book
            from app.services.notificar import notificar
            titulo, estado, err = "", "", ""
            async for db in get_user_db(uid):
                b = (await db.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
                if b:
                    titulo, estado, err = b.title or "", b.status or "", b.error_msg or ""
                break
            if estado == "complete" and _r().set(f"btq:{uid}:notif:{book_id}:ok", "1", nx=True, ex=900):
                await notificar(uid, "libro_completo", f"«{titulo}» ya está analizado", "Resúmenes, personajes, mapa y podcast listos.", book_id)
            elif estado in ("error", "shell_error") and _r().set(f"btq:{uid}:notif:{book_id}:err", "1", nx=True, ex=900):
                await notificar(uid, "libro_error", f"«{titulo}» ha fallado", err[:300], book_id)
            if not _r().get(_ak(uid)) and not _r().llen(_qk(uid)):
                lanzar_pasadas_pendientes(uid)    # lo lento (autores) empieza cuando los libros han terminado
                if _r().set(f"btq:{uid}:notif:vacia", "1", nx=True, ex=600):
                    await notificar(uid, "cola_vacia", "La cola de análisis está vacía", "No queda ningún libro por procesar.")

        threading.Thread(target=lambda: asyncio.run(_run()), daemon=True).start()
    except Exception as e:
        print(f"[NOTIF] {e}")


def update_progress(uid: str, book_id: str, phase, pct, msg: str = "", model: str = "", detail=None):
    """
    Actualiza el progreso visible del libro activo. phase/pct/msg vacíos conservan lo anterior.
    `detail` es la línea de 'qué está haciendo ahora mismo' (un mensaje nuevo la borra si no se da).
    """
    r = _r()
    # Asegurar que el libro se registra como activo (útil para disparos manuales)
    r.set(_ak(uid), book_id, ex=86400)
    key = _ik(uid, book_id)
    cur = r.hgetall(key) or {}
    msg_given = bool(msg)
    if phase is None:
        phase = cur.get("phase", "")
    if pct is None:
        pct = int(float(cur.get("pct", 0) or 0))
    if not msg:
        msg = cur.get("msg", "")
    if not model:
        model = cur.get("model", "")
    if detail is None:
        detail = cur.get("detail", "") if not msg_given else ""
    _set_info(uid, book_id, phase, pct, msg, cur.get("title", ""), model=model, detail=detail)


# ── Contadores de intentos (evitan bucles infinitos) ──────────────────────────

def bump(uid: str, book_id: str, name: str) -> int:
    """Suma 1 al contador `name` del libro y devuelve el valor nuevo (caduca a las 24 h)."""
    r = _r()
    key = f"btq:{uid}:tries:{book_id}"
    n = r.hincrby(key, name, 1)
    r.expire(key, 86400)
    return int(n)


def clear_tries(uid: str, book_id: str):
    _r().delete(f"btq:{uid}:tries:{book_id}")


# ── Recuperación tras un reinicio del worker ──────────────────────────────────

def recover_all() -> int:
    """
    Al arrancar el worker, todo lo que figuraba como 'en proceso' quedó huérfano:
    lo retoma desde donde estaba (las fases se saltan lo ya hecho) y arranca las colas paradas.
    """
    from app.workers.tasks import resume_book_task
    r = _r()
    n = 0
    for k in r.keys("btq:*:active"):
        uid = k.split(":")[1]
        book_id = r.get(k)
        if not book_id or r.get(_pk(uid)):
            continue
        r.delete(f"btq:{uid}:cancel_flag:{book_id}")
        _set_info(uid, book_id, "resume", 0, "Retomando el análisis tras un reinicio…",
                  r.hget(_ik(uid, book_id), "title") or "", model="")
        try:
            aph = json.loads(r.get(f"btq:{uid}:aphases") or "[]")
        except Exception:
            aph = []
        if aph and str(aph[0]) == "3r":        # rehacer al formato nuevo: se retoma con el mismo modo, no como análisis normal
            from app.workers.tasks import process_book_phase3
            process_book_phase3.delay(uid, book_id, chain=True, force=True, restyle=True)
        elif aph and str(aph[0]) in ("7", "7f"):   # fase de autor (foto, biografía, bibliografía): se retoma igual, no como análisis completo
            from app.workers.tasks import process_book_phase7
            process_book_phase7.delay(uid, book_id, force_bio=str(aph[0]) == "7f")
        else:
            resume_book_task.delay(uid, book_id)
        n += 1
    # Trabajos sueltos que estaban en marcha (se perdieron con el reinicio): se relanzan
    from app.workers.tasks import fix_authors_task, fill_years_task
    for k in r.keys("btq:*:job:*"):
        uid = k.split(":")[1]
        nombre = k.split(":job:", 1)[1]
        d = job_get(uid, nombre) or {}
        if d.get("estado") in ("en cola", "ejecutando", "esperando cuota"):
            print(f"[WORKER] Retomando el trabajo «{nombre}» de {uid}")
            if nombre == "fix_authors":
                fix_authors_task.apply_async(args=[uid], link=fill_years_task.si(uid))
            elif nombre == "fill_years":
                fill_years_task.delay(uid)
    for k in r.keys("btq:*:queue"):
        uid = k.split(":")[1]
        if not r.get(_ak(uid)):
            _pump(uid)
    return n


# ── Internos ──────────────────────────────────────────────────────────────────

def _pump(uid: str):
    """Arranca el siguiente libro de la cola si no hay activo y no está pausada."""
    r = _r()
    if r.get(_pk(uid)):
        return  # pausada
    if r.get(_ak(uid)):
        return  # ya hay activo

    raw = r.lpop(_qk(uid))
    if not raw:
        return  # cola vacía

    try:
        entry = json.loads(raw)
    except Exception:
        return

    book_id = entry["book_id"]
    phases  = entry.get("phases", ["1", "2", "3", "4", "podcast"])
    title   = entry.get("title", "")
    force   = entry.get("force", False)

    # TTL de seguridad: si el worker muere, el slot se libera en 2 horas
    r.set(_ak(uid), book_id, ex=86400)
    r.set(f"btq:{uid}:aphases", json.dumps(phases), ex=86400)     # qué se estaba haciendo, para retomarlo igual tras un reinicio
    _set_info(uid, book_id, "starting", 5, "Iniciando…", title, model="")

    _launch(uid, book_id, phases, title=title, force=force)


def _launch(uid: str, book_id: str, phases: list, title: str = "", force: bool = False):
    """Lanza la primera fase solicitada. La cadena interna en tasks.py hace el resto."""
    from app.workers.tasks import (
        process_book_phase1, process_book_phase2,
        process_book_phase3, process_book_phase4,
        process_book_phase5, process_book_phase6, process_book_phase7
    )
    first = phases[0] if phases else "1"
    dispatch = {
        "1": lambda: process_book_phase1.delay(uid, book_id, chain=True, force=force),
        "2": lambda: process_book_phase2.delay(uid, book_id, chain=True, force=force),
        "3": lambda: process_book_phase3.delay(uid, book_id, chain=True, force=force),
        "3r": lambda: process_book_phase3.delay(uid, book_id, chain=True, force=True, restyle=True),   # rehacer al formato nuevo
        "4": lambda: process_book_phase4.delay(uid, book_id, chain=True, force=force),
        "5": lambda: process_book_phase5.delay(uid, book_id, chain=True, force=force),
        "6": lambda: process_book_phase6.delay(uid, book_id, force=force),
        "podcast": lambda: process_book_phase6.delay(uid, book_id, force=force),
        "repair":  lambda: process_book_phase2.delay(uid, book_id, chain=True, force=force), # repair as chain start
        "7":  lambda: process_book_phase7.delay(uid, book_id),
        "7f": lambda: process_book_phase7.delay(uid, book_id, force_bio=True),   # autor completo: biografía y bibliografía de nuevo
    }
    fn = dispatch.get(str(first))
    if fn:
        res = fn()
        if hasattr(res, "id"):
            num = "".join(ch for ch in str(first) if ch.isdigit()) or str(first)
            _set_info(uid, book_id, f"phase{num}", 5,
                      "Rehaciendo los resúmenes al formato nuevo (con «Apunte»)…" if str(first) == "3r" else f"Estación {num} iniciada…",
                      title, task_id=res.id, model="")


def _set_info(uid, book_id, phase, pct, msg, title="", task_id=None, model="", detail=""):
    r = _r()
    mapping = {
        "phase": phase, "pct": str(pct),
        "msg": msg, "title": title, "ts": str(time.time()),
        "model": model, "detail": detail or ""
    }
    if task_id:
        mapping["task_id"] = task_id
    
    r.hset(_ik(uid, book_id), mapping=mapping)
    r.expire(_ik(uid, book_id), 86400)
