import asyncio
import time
import re
import json
import os
from sqlalchemy import select, delete, func, or_
from app.workers.celery_app import celery_app
from app.core.database import get_user_db
from app.models.book import Book, Chapter, Character, AnalysisJob
from app.services.ai_analyzer import (
    AIError, AIQuotaError,
    summarize_chapter, summarize_chapters_batch, batch_limits, get_character_list, generar_apuntes,
    analyze_single_character, generate_global_summary, generate_mindmap, generate_synopsis,
    generate_podcast_script, talk_to_book
)
from app.services.tts_service import synthesize_podcast
from app.core.config import settings
from app.core.timeutil import hora_local

# --- Helpers de Estado ---

MAX_DISPATCH_TRIES = 3     # veces que se reintenta una fase que no llega a completarse
MAX_CHAPTER_TRIES = 3      # intentos por capítulo antes de darlo por fallido
MAX_QUOTA_RETRIES = 200    # esperas por cuota agotada antes de rendirse (con espera creciente: más de dos días)


class QuotaRetry(Exception):
    """Excepción interna para señalizar que el worker debe reintentar por cuota."""
    def __init__(self, message, wait_seconds):
        self.message = message
        self.wait_seconds = wait_seconds
        super().__init__(self.message)


def _check_revocation(user_id: str, book_id: str):
    """Verifica si existe una orden de cancelación o si la cola ha sido limpiada."""
    from app.workers.queue_manager import _r, _ak, _ik
    r = _r()
    if r.get(f"btq:{user_id}:cancel_flag:{book_id}"):
        print(f"[WORKER] Detención detectada para {book_id}. Abortando.")
        return True
    active = r.get(_ak(user_id))
    if active and active != book_id:
        print(f"[WORKER] Cambio de libro detectado (slot ocupado por {active}). Abortando {book_id}.")
        return True
    if not r.exists(_ik(user_id, book_id)):
        print(f"[WORKER] Datos de progreso borrados. Abortando {book_id}.")
        return True
    return False


AI_CONCURRENCY = max(1, int(os.environ.get("AI_CONCURRENCY", "3")))  # llamadas a la IA en paralelo por libro


async def _get_user_api_keys(user_id: str, book_id: str = None) -> dict:
    """Claves y modelo preferido de Ajustes del usuario (los modelos concretos salen de ahí)."""
    from app.core.database import get_global_db
    from app.models.user import User
    try:
        async for db in get_global_db():
            res = await db.execute(select(User).where(User.id == user_id))
            user = res.scalar_one_or_none()
            if user:
                return {
                    "gemini": user.gemini_api_key,
                    "openai": user.openai_api_key,
                    "groq": getattr(user, 'groq_api_key', None),
                    "preferred_model": user.preferred_model,
                    "tts_voice": getattr(user, "tts_voice", None),
                    "_uid": user_id, "_bid": book_id,  # para mostrar en la cola qué modelo trabaja
                }
    except Exception as e:
        print(f"[WORKER] Error recuperando llaves: {e}")
    return {}


INICIO_ANALITICO = re.compile(r"^\s*(en (este|el) cap[ií]tulo|el cap[ií]tulo|este cap[ií]tulo|el texto (corresponde|de este))", re.I)


def _necesita_estilo(c) -> bool:
    """Resumen con el formato antiguo: sin el «Apunte» final o que empieza con «En este capítulo…». Hay que rehacerlo."""
    s = c.summary or ""
    # Solo el «Apunte» final: empezar con «El capítulo explica…» es natural en un libro de no ficción y no se puede garantizar, así que
    # no se usa como criterio (provocaba rehacer los mismos capítulos una y otra vez)
    return len((c.raw_text or "").strip()) >= 200 and c.summary_status in ("done", "pending") and len(s) > 50 and "Apunte:" not in s


def _chapter_settled(c) -> bool:
    """Capítulo que ya no necesita trabajo: resumido, sin contenido o fallado de forma definitiva."""
    if c.summary_status in ("done", "skipped", "error"):
        return True
    return bool(c.summary and len(c.summary) > 50)


async def _finalize_book_status(db, book):
    """Evalúa qué fases están realmente hechas según los datos y actualiza el estado del libro."""
    f1 = bool(book.title) and len(book.synopsis or "") >= 150  # ficha completa: título y sinopsis (el autor puede ser desconocido)

    chaps = (await db.execute(select(Chapter).where(Chapter.book_id == book.id))).scalars().all()
    f2 = len(chaps) > 0
    failed = [c for c in chaps if c.summary_status == "error" and len((c.raw_text or "").strip()) >= 200]
    f3 = f2 and not failed and all(_chapter_settled(c) for c in chaps)   # un capítulo fallado NO da la fase por buena

    n_chars = (await db.execute(select(func.count()).select_from(Character).where(Character.book_id == book.id))).scalar() or 0
    f4 = n_chars > 0

    mm = book.mindmap_data if isinstance(book.mindmap_data, dict) else {}
    f5 = bool(book.global_summary and len(book.global_summary) > 100 and mm.get("branches"))
    f6 = bool(book.podcast_script and book.podcast_audio_path)

    book.phase1_done, book.phase2_done, book.phase3_done = f1, f2, f3
    book.phase4_done, book.phase5_done, book.phase6_done = f4, f5, f6
    book.status = "complete" if all([f1, f2, f3, f4, f5, f6]) else "incomplete"
    if failed:
        book.error_msg = f"{len(failed)} de {len(chaps)} apartados no se pudieron resumir: " + ", ".join(c.title[:40] for c in failed[:5])
    elif book.error_msg and "no se pudieron resumir" in book.error_msg:
        book.error_msg = None
    await db.commit()
    missing = [p for p, d in [("F1", f1), ("F2", f2), ("F3", f3), ("F4", f4), ("F5", f5), ("F6", f6)] if not d]
    print(f"[WORKER] Sincronización final {book.id}: {book.status} (Faltan: {', '.join(missing)})")


async def _fail(db, user_id: str, book_id: str, phase: str, err, status: str = "error") -> None:
    """Fallo definitivo de una fase: queda visible en la ficha y en la cola, y se libera el slot."""
    from app.workers.queue_manager import update_progress, on_done
    msg = str(err) or type(err).__name__
    print(f"[WORKER] Error {phase}: {msg}")
    try:
        if db is not None:
            book = (await db.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
            if book:
                book.status = status
                book.error_msg = f"{phase}: {msg}"[:500]
                await db.commit()
    except Exception as e:
        print(f"[WORKER] No se pudo guardar el error en la ficha: {e}")
    update_progress(user_id, book_id, phase, 0, f"Error: {msg}", model="Error")
    on_done(user_id, book_id)


async def _dispatch_next(db, user_id, book_id, force=False):
    """Decide cuál es la siguiente tarea basándose en el estado real del libro."""
    from app.workers.queue_manager import on_done, bump
    book = (await db.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
    if not book:
        on_done(user_id, book_id)
        return

    await _finalize_book_status(db, book)

    steps = [
        (book.phase1_done, "phase1", process_book_phase1),
        (book.phase2_done, "phase2", process_book_phase2),
        (book.phase3_done, "phase3", process_book_phase3),
        (book.phase4_done, "phase4", process_book_phase4),
        (book.phase5_done, "phase5", process_book_phase5),
        (book.phase6_done, "phase6", process_book_phase6),
    ]
    for done, name, task in steps:
        if done:
            continue
        if bump(user_id, book_id, f"dispatch:{name}") > MAX_DISPATCH_TRIES:
            await _fail(db, user_id, book_id, name, f"La fase no llega a completarse tras {MAX_DISPATCH_TRIES} intentos")
            return
        if name == "phase6":
            task.delay(user_id, book_id, force=force)
        else:
            task.delay(user_id, book_id, chain=True, force=force)
        return

    print(f"[WORKER] Análisis finalizado con éxito para {book_id}")
    if book.error_msg and "no se pudieron resumir" not in book.error_msg:
        book.error_msg = None
        await db.commit()
    if book.author and bump(user_id, book_id, "phase7") == 1:
        # Complemento visible en la cola (el libro sigue «procesando» hasta terminar): biografía y bibliografía
        process_book_phase7.delay(user_id, book_id)
        return
    on_done(user_id, book_id)


def run_async(coro):
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    return loop.run_until_complete(coro)


def _run_phase(task, phase: str, user_id: str, book_id: str, coro_fn):
    """Ejecuta una fase; si la IA está sin cuota, reprograma la tarea para cuando se reinicie."""
    from app.workers.queue_manager import update_progress
    if task.request.retries > 0:
        update_progress(user_id, book_id, phase, None, "IA disponible de nuevo: se retoma el análisis", model="Reanudando")
    try:
        res = run_async(coro_fn())
        if task.request.retries > 0:
            from app.workers.queue_manager import avisar_cuota_vuelta
            avisar_cuota_vuelta(user_id)   # la fase ha avanzado tras esperar: la cuota ha vuelto
        return res
    except QuotaRetry as qr:
        # La hora de reintento del aviso es la REAL: la espera efectiva (creciente) puede ser mayor que la de la cuota
        espera = max(int(qr.wait_seconds), min(1800, 120 * (task.request.retries + 1)))
        msg = re.sub(r"\s*Reintento a las \d\d:\d\d", "", qr.message.replace("Sin IA disponible: ", "")).rstrip(". ")
        update_progress(user_id, book_id, phase, None, f"{msg}. Reintento a las {hora_local(time.time() + espera)}", model="Agotado")
        from app.workers.queue_manager import avisar_cuota_agotada
        avisar_cuota_agotada(user_id, time.time() + espera)
        if task.request.retries >= MAX_QUOTA_RETRIES:
            async def _giveup():
                async for db in get_user_db(user_id):
                    await _fail(db, user_id, book_id, phase, "IA sin cuota durante demasiado tiempo")
            return run_async(_giveup())
        # Espera creciente (2, 4, 6… hasta 30 min): con esperas cortas, 60 reintentos se agotaban en una hora y la fase
        # se daba por fallida en mitad de la noche
        print(f"[WORKER] Reintentando {phase} en {espera}s por cuota (reintento {task.request.retries + 1}).")
        raise task.retry(exc=qr, countdown=espera, max_retries=MAX_QUOTA_RETRIES)


async def _get_summaries_text(db, book_id):
    res = await db.execute(select(Chapter).where(Chapter.book_id == book_id, Chapter.summary_status == "done").order_by(Chapter.order))
    return "\n\n".join([f"[{c.title}]\n{c.summary}" for c in res.scalars().all() if c.summary])


async def _ensure_synopsis(db, book, keys, user_id, book_id, strict: bool = False):
    """
    Deja la ficha con sinopsis: 1) la del editor en tiendas online; 2) si no, se redacta con el texto del libro
    (resúmenes de los primeros capítulos o, si aún no hay, el texto del propio archivo).
    `strict`: es la fase 1; un fallo de la IA no se traga (la fase espera la cuota o falla de forma visible).
    """
    if book.synopsis and len(book.synopsis) >= 150:
        return
    from app.workers.queue_manager import update_progress, bump
    try:
        from app.services.book_web import search_web_sources
        web = {}
        if bump(user_id, book_id, "syn_web") <= 1:  # una sola vez por análisis: las tiendas limitan las consultas
            update_progress(user_id, book_id, None, None, "", detail="Buscando la sinopsis del editor en tiendas online…")
            web = await search_web_sources(book.title, book.author)
        if web.get("synopsis") and len(web["synopsis"]) >= 150:
            book.synopsis = web["synopsis"]
            if web.get("isbn") and not book.isbn:
                book.isbn = web["isbn"]
            await db.commit()
            return
    except Exception as e:
        print(f"[WORKER] Sinopsis en tiendas online: {e}")
    try:
        chaps = (await db.execute(select(Chapter).where(Chapter.book_id == book_id).order_by(Chapter.order).limit(12))).scalars().all()
        done = [c for c in chaps if c.summary_status == "done" and c.summary]
        if len(done) >= 3:
            text = "\n\n".join(f"[{c.title}]\n{c.summary}" for c in done)
        else:
            pieces = [(c.title, c.raw_text or "") for c in chaps]
            if not pieces and book.file_path:  # fase 1: todavía no hay capítulos, se lee el archivo
                from app.services.book_parser import parse_book_structure
                update_progress(user_id, book_id, None, None, "", detail="Leyendo el principio del libro para redactar la sinopsis…")
                struct = await parse_book_structure(book.file_path, book.file_type)
                pieces = [(c["title"], c.get("text", "")) for c in struct.get("chapters", [])[:12]]
            parts_, total_ = [], 0
            for title_, body in pieces:
                body = body.strip()
                if len(body) < 500:
                    continue
                parts_.append(f"[{title_}]\n{body[:4000]}")
                total_ += min(len(body), 4000)
                if total_ >= 12000:
                    break
            text = "\n\n".join(parts_)
        if not text:
            if strict:
                raise AIError("No se encontró texto del libro para redactar la sinopsis")
            return
        update_progress(user_id, book_id, None, None, "", detail="Redactando la sinopsis con el principio del libro…")
        syn, _m = await generate_synopsis(book.title, book.author or "autor desconocido", text,
                                          api_keys=keys, user_id=user_id, book_id=book_id)
        if syn and len(syn) > 150:
            book.synopsis = syn
            await db.commit()
        elif strict:
            raise AIError("La IA no devolvió una sinopsis válida")
    except Exception as e:
        if strict:
            raise
        print(f"[WORKER] Sinopsis a partir del texto: {e}")


def _apply_meta(book, meta: dict):
    for k, v in (meta or {}).items():
        if hasattr(book, k) and v:
            setattr(book, k, v)


# --- LAS 6 ESTACIONES DEL ANÁLISIS ---

# FASE 1: IDENTIFICACION
@celery_app.task(name="process_book_phase1", bind=True)
def process_book_phase1(self, user_id: str, book_id: str, chain: bool = True, force: bool = False):
    from app.services.book_identifier import identify_book
    from app.workers.queue_manager import update_progress, on_done

    async def _p1():
        async for db in get_user_db(user_id):
            try:
                book = (await db.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
                if not book:
                    return
                if book.phase1_done and not force:
                    if chain:
                        await _dispatch_next(db, user_id, book_id)
                    else:
                        on_done(user_id, book_id)
                    return

                update_progress(user_id, book_id, "phase1", 5, "F1: Identificando libro y autor...")
                keys = await _get_user_api_keys(user_id, book_id)

                async def save_stage(meta: dict, label: str):
                    """Cada etapa se guarda al momento: la ficha se va llenando sin esperar al final."""
                    _apply_meta(book, meta)
                    await db.commit()
                    update_progress(user_id, book_id, "phase1", None, f"F1: {label}")

                meta = await identify_book(book.file_path, book.file_type, book.title,
                                           os.path.join(settings.COVERS_DIR, user_id), book_id,
                                           api_keys=keys, on_stage=save_stage,
                                           on_step=lambda m: update_progress(user_id, book_id, None, None, "", detail=m))
                _apply_meta(book, meta)
                await db.commit()
                # La fase 1 no termina sin sinopsis: tiendas online o, si no, el propio libro
                await _ensure_synopsis(db, book, keys, user_id, book_id, strict=True)
                book.phase1_done = True
                book.status = "identified"
                await db.commit()

                if chain:
                    await _dispatch_next(db, user_id, book_id)
                else:
                    on_done(user_id, book_id)
            except AIQuotaError as qe:
                raise QuotaRetry(str(qe), qe.wait_seconds)
            except Exception as e:
                await _fail(db, user_id, book_id, "phase1", e)

    return _run_phase(self, "phase1", user_id, book_id, _p1)


# FASE 2: ESTRUCTURA
@celery_app.task(name="process_book_phase2", bind=True)
def process_book_phase2(self, user_id: str, book_id: str, chain: bool = True, force: bool = False):
    from app.services.book_parser import parse_book_structure
    from app.workers.queue_manager import update_progress, on_done

    async def _p2():
        async for db in get_user_db(user_id):
            try:
                book = (await db.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
                if not book:
                    return
                if book.phase2_done and not force:
                    if chain:
                        await _dispatch_next(db, user_id, book_id)
                    else:
                        on_done(user_id, book_id)
                    return

                update_progress(user_id, book_id, "phase2", 5, "F2: Detectando partes y capítulos...",
                                detail="Leyendo el índice del libro y extrayendo el texto de cada capítulo…")
                from app.services.book_parser import detect_drm, texto_ilegible
                drm = detect_drm(book.file_path, book.file_type)
                if drm:
                    raise AIError(drm)
                struct = await parse_book_structure(book.file_path, book.file_type)
                chapters = struct.get("chapters", [])
                if not chapters:
                    raise AIError("No se detectó ningún capítulo en el archivo")
                ilegible = texto_ilegible(chapters)
                if ilegible:
                    raise AIError(ilegible)
                await db.execute(delete(Chapter).where(Chapter.book_id == book_id))
                for i, chap in enumerate(chapters):
                    db.add(Chapter(book_id=book_id, title=chap["title"][:250], order=i,
                                   page_start=chap.get("page_start"), page_end=chap.get("page_end"),
                                   raw_text=chap.get("text", "")[:200000]))
                # Se rehacen los capítulos: lo que dependía de ellos hay que recalcularlo
                book.phase3_done = book.phase4_done = book.phase5_done = False
                book.phase2_done = True
                book.status = "structured"
                await db.commit()
                update_progress(user_id, book_id, "phase2", 100, f"F2: {len(chapters)} capítulos detectados")

                if chain:
                    await _dispatch_next(db, user_id, book_id, force=False)
                else:
                    on_done(user_id, book_id)
            except Exception as e:
                await _fail(db, user_id, book_id, "phase2", e)

    return _run_phase(self, "phase2", user_id, book_id, _p2)


# FASE 3: RESUMENES DE CAPITULOS
@celery_app.task(name="process_book_phase3", bind=True)
def process_book_phase3(self, user_id: str, book_id: str, chain: bool = True, force: bool = False, restyle: bool = False):
    from app.workers.queue_manager import update_progress, on_done

    async def _p3():
        async for db in get_user_db(user_id):
            try:
                book = (await db.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
                if not book:
                    return
                if book.phase3_done and not force:
                    if chain:
                        await _dispatch_next(db, user_id, book_id)
                    else:
                        on_done(user_id, book_id)
                    return

                chaps = (await db.execute(select(Chapter).where(Chapter.book_id == book_id).order_by(Chapter.order))).scalars().all()
                total = len(chaps)
                keys = await _get_user_api_keys(user_id, book_id)
                char_limit, max_group = await batch_limits(keys)

                if force and not restyle and self.request.retries == 0:  # tras una espera por cuota no se rehace lo ya hecho
                    for c in chaps:
                        if c.summary_status in ("done", "error"):
                            c.summary_status = "pending"
                    book.phase3_done = False   # las bolas de fase pasan a naranja mientras se rehacen los resúmenes
                # Apartados sin contenido narrativo: no se gasta IA
                for c in chaps:
                    n = len((c.raw_text or "").strip())
                    # Portadillas («CUARTA PARTE», «LIBRO II»…) con epígrafe: no hay nada que resumir
                    portadilla = n < 1500 and re.match(r"^\s*(primera|segunda|tercera|cuarta|quinta|sexta|s[eé]ptima|octava|novena|d[eé]cima|parte|libro|part|book)\b",
                                                       c.title or "", re.I) and not re.search(r"cap[ií]tulo", c.title or "", re.I)
                    if (n < 200 or portadilla) and c.summary_status != "done":
                        c.summary_status = "skipped"
                await db.commit()

                if restyle:
                    # Formato nuevo: se AÑADE el «Apunte» a los resúmenes que no lo tienen, a partir del propio resumen (sin volver a leer
                    # el capítulo ni rehacerlo). Son llamadas cortas de 10 capítulos; si la IA falla, el resumen queda como estaba.
                    from app.workers.queue_manager import _r as _rq
                    faltan = [c for c in chaps if _necesita_estilo(c)]
                    update_progress(user_id, book_id, "phase3", 5,
                                    f"Formato nuevo: añadiendo el «Apunte» a {len(faltan)} resúmenes", model="Buscando IA...")
                    hechos_n = 0
                    fallos_seguidos = 0
                    for i in range(0, len(faltan), 10):
                        if _check_revocation(user_id, book_id):
                            on_done(user_id, book_id)
                            return
                        grupo = faltan[i:i + 10]
                        def _ev(c):
                            e = c.key_events
                            if isinstance(e, str):
                                try:
                                    e = json.loads(e)
                                except Exception:
                                    e = []
                            return e or []
                        res, m, ultimo_error = {}, None, ""
                        for intento in range(3):      # un fallo suelto de la IA no debe dejar el lote sin hacer y pasar al siguiente libro
                            try:
                                res, m = await generar_apuntes([(c.title, c.summary, _ev(c)) for c in grupo], book.title, book.author,
                                                               api_keys=keys, user_id=user_id, book_id=book_id)
                                if res:
                                    break
                                ultimo_error = "la IA no devolvió apuntes utilizables"
                            except AIQuotaError:
                                raise
                            except Exception as e:
                                ultimo_error = f"{type(e).__name__}: {str(e)[:120]}"
                                print(f"[WORKER] Apuntes de «{book.title}» (intento {intento + 1}): {ultimo_error}")
                            update_progress(user_id, book_id, "phase3", None, "", detail=f"Reintentando el lote de apuntes ({intento + 1}/3): {ultimo_error}")
                            await asyncio.sleep(20)
                        if not res:
                            fallos_seguidos += 1
                            if fallos_seguidos >= 2:   # la IA no responde: se espera y se retoma este libro, en vez de recorrer toda la cola sin hacer nada
                                raise AIQuotaError(f"La IA no responde al añadir apuntes ({ultimo_error})", 300)
                        else:
                            fallos_seguidos = 0
                        for pos, c in enumerate(grupo, 1):
                            if pos in res:
                                c.summary = c.summary.rstrip() + "\n\nApunte: " + res[pos]
                                hechos_n += 1
                        await db.commit()
                        update_progress(user_id, book_id, "phase3", int(min(i + 10, len(faltan)) / max(len(faltan), 1) * 100),
                                        f"Formato nuevo: «Apunte» añadido a {hechos_n} de {len(faltan)} resúmenes", model=m)
                    await _finalize_book_status(db, book)
                    if chain:
                        await _dispatch_next(db, user_id, book_id)
                    else:
                        on_done(user_id, book_id)
                    return
                else:
                    # al forzar, un capítulo «pending» se rehace aunque conserve el resumen anterior
                    pending = [c for c in chaps if (force and c.summary_status == "pending") or not _chapter_settled(c)]

                # La sinopsis no espera a los resúmenes: tiendas online y, si no, los primeros capítulos
                await _ensure_synopsis(db, book, keys, user_id, book_id)

                def store(ch, res):
                    ch.summary = res["summary"]
                    ch.key_events = res.get("key_events", [])
                    ch.summary_status = "done"

                async def summarize_one(ch):
                    """Un capítulo, con intentos acotados. Devuelve (resumen, modelo) o None si no hay forma."""
                    for attempt in range(MAX_CHAPTER_TRIES):
                        try:
                            return await summarize_chapter(ch.title, ch.raw_text, book.title, book.author,
                                                           api_keys=keys, user_id=user_id, book_id=book_id)
                        except AIQuotaError:
                            raise
                        except Exception as e:
                            print(f"[WORKER] F3 «{ch.title}» intento {attempt + 1}/{MAX_CHAPTER_TRIES}: {e}")
                            await asyncio.sleep(2)
                    return None

                async def run_group(group):
                    """Una unidad de trabajo (lote de capítulos cortos o un capítulo). -> [(capítulo, resultado|None, modelo)]"""
                    if stop.is_set():
                        return []
                    async with sem:
                        if stop.is_set():
                            return []
                        out, leftovers = [], list(group)
                        if len(group) > 1:
                            try:
                                res, m = await summarize_chapters_batch([(c.title, c.raw_text) for c in group], book.title,
                                                                        book.author, api_keys=keys, user_id=user_id, book_id=book_id)
                                leftovers = []
                                for pos, c in enumerate(group, 1):
                                    if pos in res:
                                        out.append((c, res[pos], m))
                                    else:
                                        leftovers.append(c)
                            except AIQuotaError:
                                raise
                            except Exception as e:
                                print(f"[WORKER] F3 lote falló, se hace uno a uno: {e}")
                                leftovers = list(group)
                        for c in leftovers:
                            if stop.is_set():
                                break
                            r = await summarize_one(c)
                            out.append((c, r[0] if r else None, r[1] if r else None))
                        return out

                # Unidades de trabajo: capítulos cortos y consecutivos se agrupan en una sola llamada
                groups, i = [], 0
                while i < len(pending):
                    group = [pending[i]]
                    size = len(pending[i].raw_text or "")
                    if size <= 8000 and max_group > 1:
                        j = i + 1
                        while j < len(pending) and len(group) < max_group:
                            n = len(pending[j].raw_text or "")
                            if n > 8000 or size + n > char_limit or pending[j].order != group[-1].order + 1:
                                break
                            group.append(pending[j])
                            size += n
                            j += 1
                    groups.append(group)
                    i += len(group)

                sem = asyncio.Semaphore(AI_CONCURRENCY)
                stop = asyncio.Event()
                tasks_ = [asyncio.ensure_future(run_group(g)) for g in groups]
                settled = total - len(pending)
                update_progress(user_id, book_id, "phase3", int(settled / max(total, 1) * 100),
                                (f"Formato nuevo: rehaciendo {len(pending)} resúmenes ({len(groups)} llamadas)" if restyle else
                                 f"F3: Resumiendo {len(pending)} capítulos ({len(groups)} llamadas, {AI_CONCURRENCY} a la vez)"),
                                model="Buscando IA...")
                syn_tried = False
                last_model = None
                unanswered = 0
                try:
                    for fut in asyncio.as_completed(tasks_):
                        if _check_revocation(user_id, book_id):
                            stop.set()
                            for t in tasks_:
                                t.cancel()
                            on_done(user_id, book_id)
                            return
                        for ch, res, model_used in await fut:
                            if restyle and res:
                                _rq().sadd(f"btq:{user_id}:restyle_done", str(ch.id))
                            if res:
                                store(ch, res)
                                last_model = model_used
                            elif restyle:
                                ch.summary_status = "done"     # se queda el resumen anterior
                            else:
                                # Sin respuesta de ningún modelo: el capítulo sigue pendiente y la fase se pausa y se reintenta;
                                # solo tras 3 rondas fallidas se da por fallado de forma definitiva
                                from app.workers.queue_manager import bump
                                if bump(user_id, book_id, f"chfail:{ch.id}") >= 3:
                                    ch.summary_status = "error"
                                else:
                                    ch.summary_status = "pending"
                                    unanswered += 1
                            settled += 1
                        await db.commit()
                        update_progress(user_id, book_id, "phase3", int(settled / max(total, 1) * 100),
                                        (f"Formato nuevo: {settled - (total - len(pending))} de {len(pending)} resúmenes rehechos" if restyle else
                                         f"F3: {settled} de {total} capítulos resumidos"), model=last_model)
                        # Con unos cuantos resumidos ya se puede redactar la sinopsis: no esperar al final
                        if not syn_tried and sum(1 for c in chaps if c.summary_status == "done") >= min(8, total):
                            syn_tried = True
                            await _ensure_synopsis(db, book, keys, user_id, book_id)
                except BaseException:
                    stop.set()
                    for t in tasks_:
                        t.cancel()
                    await asyncio.gather(*tasks_, return_exceptions=True)
                    await db.commit()  # lo ya resumido se conserva
                    raise

                await _ensure_synopsis(db, book, keys, user_id, book_id)
                await db.commit()
                if unanswered:
                    raise QuotaRetry(f"Sin respuesta de la IA en {unanswered} capítulos: fase en pausa, reintento a las "
                                     f"{hora_local(time.time() + 900)}", 900)
                await _finalize_book_status(db, book)
                if chain:
                    await _dispatch_next(db, user_id, book_id)
                else:
                    on_done(user_id, book_id)
            except AIQuotaError as qe:
                raise QuotaRetry(str(qe), qe.wait_seconds)
            except QuotaRetry:
                raise
            except Exception as e:
                await _fail(db, user_id, book_id, "phase3", e)

    return _run_phase(self, "phase3", user_id, book_id, _p3)


# FASE 4: PERSONAJES
@celery_app.task(name="process_book_phase4", bind=True)
def process_book_phase4(self, user_id: str, book_id: str, chain: bool = True, force: bool = False):
    from app.workers.queue_manager import update_progress, on_done

    async def _p4():
        async for db in get_user_db(user_id):
            try:
                book = (await db.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
                if not book:
                    return
                if book.phase4_done and not force:
                    if chain:
                        await _dispatch_next(db, user_id, book_id)
                    else:
                        on_done(user_id, book_id)
                    return

                update_progress(user_id, book_id, "phase4", 5, "F4: Extrayendo personajes...", model="Buscando IA...")
                keys = await _get_user_api_keys(user_id, book_id)
                chaps = (await db.execute(select(Chapter).where(Chapter.book_id == book_id, Chapter.summary_status == "done").order_by(Chapter.order))).scalars().all()
                pairs = [(c.title, c.summary) for c in chaps if c.summary]
                all_summaries = "\n\n".join(f"[{t}]\n{s}" for t, s in pairs)
                if not all_summaries:
                    raise AIError("No hay resúmenes de capítulos para extraer personajes")

                char_list, m_list = await get_character_list(all_summaries, api_keys=keys, user_id=user_id, book_id=book_id)
                if not char_list:
                    raise AIError("La IA no detectó personajes")

                existing = (await db.execute(select(Character).where(Character.book_id == book_id))).scalars().all()
                existing_names = {c.name.lower() for c in existing}
                targets = char_list[:15]

                todo = [c for c in targets if force or c["name"].lower() not in existing_names]
                sem = asyncio.Semaphore(AI_CONCURRENCY)

                async def sheet(c):
                    """Ficha de un personaje (2 intentos). -> (nombre, ficha|None, modelo)"""
                    name = c["name"]
                    low_name, first = name.lower(), name.lower().split()[0]
                    # Contexto del personaje: los capítulos donde aparece (si no, todo el libro)
                    mention = [f"[{t}]\n{s_}" for t, s_ in pairs if low_name in s_.lower() or (len(first) >= 4 and first in s_.lower())]
                    context = "\n\n".join(mention) if mention else all_summaries
                    async with sem:
                        for attempt in range(2):
                            try:
                                d, m = await analyze_single_character(name, c.get("is_main"), context, book.title,
                                                                      api_keys=keys, user_id=user_id, book_id=book_id)
                                return name, d, m
                            except AIQuotaError:
                                raise
                            except Exception as e:
                                print(f"[WORKER] F4 ficha de {name} intento {attempt + 1}: {e}")
                        return name, None, None

                update_progress(user_id, book_id, "phase4", 10, f"F4: Fichas de {len(todo)} personajes ({AI_CONCURRENCY} a la vez)", model=m_list)
                jobs = [asyncio.ensure_future(sheet(c)) for c in todo]
                done_n = 0
                try:
                    for fut in asyncio.as_completed(jobs):
                        if _check_revocation(user_id, book_id):
                            for j in jobs:
                                j.cancel()
                            on_done(user_id, book_id)
                            return
                        name, detail, m_detail = await fut
                        done_n += 1
                        if detail:
                            await db.execute(delete(Character).where(Character.book_id == book_id, func.lower(Character.name) == name.lower()))
                            db.add(Character(book_id=book_id, **detail))
                            await db.commit()
                        update_progress(user_id, book_id, "phase4", int(done_n / max(len(todo), 1) * 100),
                                        f"F4: {done_n} de {len(todo)} fichas de personaje", model=m_detail)
                except BaseException:
                    for j in jobs:
                        j.cancel()
                    await asyncio.gather(*jobs, return_exceptions=True)
                    raise

                await _finalize_book_status(db, book)
                if chain:
                    await _dispatch_next(db, user_id, book_id, force=False)
                else:
                    on_done(user_id, book_id)
            except AIQuotaError as qe:
                raise QuotaRetry(str(qe), qe.wait_seconds)
            except Exception as e:
                await _fail(db, user_id, book_id, "phase4", e)

    return _run_phase(self, "phase4", user_id, book_id, _p4)


# FASE 5: MAPA MENTAL Y RESUMEN GLOBAL
@celery_app.task(name="process_book_phase5", bind=True)
def process_book_phase5(self, user_id: str, book_id: str, chain: bool = True, force: bool = False):
    from app.workers.queue_manager import update_progress, on_done

    async def _p5():
        async for db in get_user_db(user_id):
            try:
                book = (await db.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
                if not book:
                    return
                if book.phase5_done and not force:
                    if chain:
                        await _dispatch_next(db, user_id, book_id)
                    else:
                        on_done(user_id, book_id)
                    return

                update_progress(user_id, book_id, "phase5", 10, "F5: Iniciando ensayo y mapa...", model="Buscando IA...")
                keys = await _get_user_api_keys(user_id, book_id)
                all_summaries = await _get_summaries_text(db, book_id)
                if not all_summaries:
                    raise AIError("No hay resúmenes de capítulos para el ensayo")
                await _ensure_synopsis(db, book, keys, user_id, book_id)

                if force or not (book.global_summary and len(book.global_summary) > 100):
                    if _check_revocation(user_id, book_id):
                        on_done(user_id, book_id)
                        return
                    essay, m_ensayo = await generate_global_summary(all_summaries, book.title, book.author, api_keys=keys, user_id=user_id, book_id=book_id)
                    book.global_summary = essay
                    await db.commit()
                    update_progress(user_id, book_id, "phase5", 50, "F5: Ensayo completado", model=m_ensayo)

                mm = book.mindmap_data if isinstance(book.mindmap_data, dict) else {}
                if force or not mm.get("branches"):
                    if _check_revocation(user_id, book_id):
                        on_done(user_id, book_id)
                        return
                    book.mindmap_data, m_mapa = await generate_mindmap(all_summaries, book.title, api_keys=keys, user_id=user_id, book_id=book_id)
                    await db.commit()
                    update_progress(user_id, book_id, "phase5", 90, "F5: Mapa mental completado", model=m_mapa)

                if chain:
                    await _dispatch_next(db, user_id, book_id, force=False)
                else:
                    await _finalize_book_status(db, book)
                    on_done(user_id, book_id)
            except AIQuotaError as qe:
                raise QuotaRetry(str(qe), qe.wait_seconds)
            except Exception as e:
                await _fail(db, user_id, book_id, "phase5", e)

    return _run_phase(self, "phase5", user_id, book_id, _p5)


# FASE 6: PODCAST
@celery_app.task(name="process_book_phase6", bind=True)
def process_book_phase6(self, user_id: str, book_id: str, force: bool = False):
    from app.workers.queue_manager import update_progress, on_done

    async def _p6():
        async for db in get_user_db(user_id):
            try:
                book = (await db.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
                if not book:
                    return
                if book.phase6_done and not force:
                    on_done(user_id, book_id)
                    return
                if _check_revocation(user_id, book_id):
                    on_done(user_id, book_id)
                    return

                keys = await _get_user_api_keys(user_id, book_id)
                if force or not (book.podcast_script and len(book.podcast_script) > 200):
                    update_progress(user_id, book_id, "phase6", 10, "F6: Creando guion de podcast...", model="Buscando IA...")
                    char_res = await db.execute(select(Character).where(Character.book_id == book_id).limit(5))
                    chars = [{"name": c.name, "personality": c.personality} for c in char_res.scalars().all()]
                    script, m_script = await generate_podcast_script(book.title, book.author, book.global_summary, chars,
                                                                     api_keys=keys, user_id=user_id, book_id=book_id)
                    book.podcast_script = script
                    await db.commit()
                    update_progress(user_id, book_id, "phase6", 40, "F6: Guion finalizado", model=m_script)

                update_progress(user_id, book_id, "phase6", 50, "F6: Generando audio (TTS)...")
                audio_path = os.path.join(settings.AUDIO_DIR, user_id, f"{book_id}.mp3")
                os.makedirs(os.path.dirname(audio_path), exist_ok=True)
                try:
                    await synthesize_podcast(book.podcast_script, audio_path, api_keys=keys)
                except Exception as e:
                    # El guion queda guardado; el audio se puede reintentar sin repetir el guion
                    await _fail(db, user_id, book_id, "phase6", f"Error en la generación de audio: {e}", status="incomplete")
                    return
                book.podcast_audio_path = audio_path
                book.phase6_done = True
                book.podcast_duration = int(len(book.podcast_script.split()) / 2.5)  # ~150 ppm
                await db.commit()
                await _dispatch_next(db, user_id, book_id)
            except AIQuotaError as qe:
                raise QuotaRetry(str(qe), qe.wait_seconds)
            except Exception as e:
                await _fail(db, user_id, book_id, "phase6", e)

    return _run_phase(self, "phase6", user_id, book_id, _p6)


# --- MANTENIMIENTO Y OTROS ---

# FASE 7 (complemento): BIOGRAFÍA Y BIBLIOGRAFÍA DEL AUTOR
@celery_app.task(name="process_book_phase7", bind=True)
def process_book_phase7(self, user_id: str, book_id: str, force_bio: bool = False):
    """
    Se ejecuta cuando las 6 fases ya están completas y el libro sigue en la cola (se ve en el panel).
    Si el autor ya existe en la biblioteca, su biografía NO se rehace (se reutiliza) y solo se actualiza la
    bibliografía, añadiendo lo nuevo sobre lo que ya había. Es un complemento: si falla, el libro sigue completo.
    """
    from app.workers.queue_manager import update_progress, on_done

    async def _p7():
        async for db in get_user_db(user_id):
            try:
                book = (await db.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
                if not book or not book.author:
                    return
                keys = await _get_user_api_keys(user_id, book_id)
                from app.services.book_identifier import get_author_bio_rich, get_author_bibliography
                same = (await db.execute(select(Book).where(func.lower(Book.author) == book.author.lower()))).scalars().all()
                known_bio = None if force_bio else next((b.author_bio for b in same if b.author_bio), None)
                known_bib = max((b.author_bibliography for b in same if b.author_bibliography), key=len, default=None)

                bio = known_bio
                if bio:
                    update_progress(user_id, book_id, "phase7", 20, "F7: Autor ya en la biblioteca: biografía reutilizada")
                else:
                    update_progress(user_id, book_id, "phase7", 15, "F7: Biografía del autor", model="Buscando IA...",
                                    detail="Wikipedia (es/en) y redacción con la IA…")
                    try:
                        bio = await get_author_bio_rich(book.author, api_keys=keys)
                    except Exception as e:
                        print(f"[WORKER] Biografía de {book.author}: {e}")
                for b in same:
                    if bio and not b.author_bio:
                        b.author_bio = bio
                try:
                    from app.services.book_identifier import find_author_info
                    if not any(b.author_photo for b in same):
                        info = await find_author_info(book.author)
                        for b in same:
                            b.author_photo = info.get("photo", "")
                            if info.get("years"):
                                b.author_years = info["years"]
                except Exception as e:
                    print(f"[WORKER] Foto de {book.author}: {e}")
                await db.commit()

                update_progress(user_id, book_id, "phase7", 50,
                                "F7: Actualizando la bibliografía del autor" if known_bib else "F7: Bibliografía del autor",
                                detail="Google Books y Open Library…")
                try:
                    biblio = await get_author_bibliography(
                        book.author, api_keys=keys, known=known_bib, library=[b.title for b in same],
                        on_step=lambda m: update_progress(user_id, book_id, "phase7", None, "", detail=m))
                except Exception as e:
                    print(f"[WORKER] Bibliografía de {book.author}: {e}")
                    biblio = None
                if biblio:
                    for b in same:
                        b.author_bibliography = biblio
                    await db.commit()
                update_progress(user_id, book_id, "phase7", 100, "F7: Autor completado")
            except Exception as e:  # complemento: nunca estropea un libro ya completo
                print(f"[WORKER] F7 (autor): {e}")
            finally:
                on_done(user_id, book_id)

    try:
        return run_async(_p7())
    except Exception as e:
        print(f"[WORKER] F7 (autor): {e}")
        on_done(user_id, book_id)


@celery_app.task(name="resume_book_task")
def resume_book_task(user_id: str, book_id: str):
    """Retoma un libro desde su primera fase pendiente (tras reiniciar el worker)."""
    async def _rb():
        async for db in get_user_db(user_id):
            await _dispatch_next(db, user_id, book_id)
    return run_async(_rb())


@celery_app.task(name="summarize_chapter_task")
def summarize_chapter_task(user_id: str, book_id: str, chapter_id: str):
    """Resume un capítulo a petición y sigue con los pendientes del libro."""
    from app.workers.queue_manager import update_progress, on_done

    async def _sc():
        async for db in get_user_db(user_id):
            book = (await db.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
            ch = (await db.execute(select(Chapter).where(Chapter.id == chapter_id, Chapter.book_id == book_id))).scalar_one_or_none()
            if not book or not ch:
                on_done(user_id, book_id)
                return

            update_progress(user_id, book_id, "phase3", 50, f"Analizando {ch.title}...", model="Buscando IA...")
            keys = await _get_user_api_keys(user_id)
            try:
                res, model_used = await summarize_chapter(ch.title, ch.raw_text, book.title, book.author,
                                                          api_keys=keys, user_id=user_id, book_id=book_id)
                ch.summary = res["summary"]
                ch.key_events = res.get("key_events", [])
                ch.summary_status = "done"
                await db.commit()
                update_progress(user_id, book_id, "phase3", 100, f"Completado: {ch.title}", model=model_used)
            except Exception as e:
                ch.summary_status = "error"
                await db.commit()
                await _fail(db, user_id, book_id, "phase3", e)
                return

            nxt = (await db.execute(
                select(Chapter).where(Chapter.book_id == book_id,
                                      or_(Chapter.summary_status == None, Chapter.summary_status == "pending"))
                .order_by(Chapter.order).limit(1))).scalar_one_or_none()
            if nxt and nxt.raw_text and len(nxt.raw_text) >= 200:
                summarize_chapter_task.delay(user_id, book_id, nxt.id)
            else:
                await _dispatch_next(db, user_id, book_id)

    return run_async(_sc())

@celery_app.task(name="reanalyze_characters_task")
def reanalyze_characters_task(user_id: str, book_id: str):
    return process_book_phase4.delay(user_id, book_id, chain=False, force=True)

@celery_app.task(name="reidentify_author_task")
def reidentify_author_task(user_id: str, author_name: str):
    # Lógica de autor simplificada
    async def _ra():
        async for db in get_user_db(user_id):
            keys = await _get_user_api_keys(user_id)
            from app.services.book_identifier import get_author_bio_in_spanish
            bio = await get_author_bio_in_spanish(author_name, api_keys=keys)
            books = (await db.execute(select(Book).where(Book.author == author_name))).scalars().all()
            for b in books: b.author_bio = bio
            await db.commit()
            # Bibliografía ya guardada: sin duplicados y sin las ediciones/traducciones de los libros que ya tienes
            stored = max((b.author_bibliography for b in books if b.author_bibliography), key=len, default=None)
            if stored:
                from app.services.biblio_dedupe import reconcile
                from app.services.ai_analyzer import _call_ai
                try:
                    limpia = await reconcile(stored, [b.title for b in books], author_name, _call_ai, api_keys=keys, status={"ok": True})
                    if limpia:
                        for b in books: b.author_bibliography = limpia
                        await db.commit()
                except Exception as e:
                    print(f"[WORKER] Limpieza de la bibliografía de {author_name}: {e}")
    return run_async(_ra())

@celery_app.task(name="fetch_shell_metadata")
def fetch_shell_metadata(user_id: str, book_id: str):
    """Tarea de background para buscar metadatos de un libro shell (sin archivo)."""
    from app.services.book_identifier import search_book_metadata, download_cover
    from app.workers.queue_manager import update_progress
    async def _fsm():
        async for db in get_user_db(user_id):
            book = (await db.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
            if not book: return
            
            update_progress(user_id, book_id, "phase1", 20, "Buscando metadatos...")
            keys = await _get_user_api_keys(user_id)
            
            meta = await search_book_metadata(book.title, book.author, api_keys=keys)
            if meta:
                for k, v in meta.items():
                    if hasattr(book, k) and v: setattr(book, k, v)
                
                # Descargar portada si hay URL
                if meta.get("cover_url"):
                    local = await download_cover(meta["cover_url"], os.path.join(settings.COVERS_DIR, user_id), book_id)
                    if local: book.cover_local = local
                
                await db.commit()
                update_progress(user_id, book_id, "phase1", 100, "Metadatos listos")
            else:
                update_progress(user_id, book_id, "phase1", 100, "No se encontraron metadatos adicionales")
                
    return run_async(_fsm())


def _esperar_cola_de_libros(task, user_id: str, nombre: str) -> bool:
    """Las pasadas de autores son lentas (fuentes externas que limitan el ritmo): ceden el turno mientras haya libros en la cola, más
    rápida. La tarea TERMINA al momento (no se reprograma con espera: Celery retiene esas tareas y, con prefetch 1, dejarían sin turno
    a la cola de libros) y `lanzar_pasadas_pendientes` la vuelve a lanzar cuando la cola queda vacía."""
    from app.workers.queue_manager import _r, _ak, _qk, _pk, job_set
    r = _r()
    if not r.get(_pk(user_id)) and (r.get(_ak(user_id)) or r.llen(_qk(user_id))):
        job_set(user_id, nombre, "en cola", "Espera a que acabe la cola de libros (es más rápida)", espera_cola=True)
        return True
    return False


@celery_app.task(name="fill_years_task", bind=True)
def fill_years_task(self, user_id: str):
    """
    Completa lo que falta: año de publicación, carátula y sinopsis de los libros (fichas incluidas) y de las obras de las
    bibliografías de los autores; y limpia las bibliografías sin unificar. Tolerante y lenta a propósito (las fuentes limitan).
    """
    if _esperar_cola_de_libros(self, user_id, "fill_years"):
        return

    async def _fy():
        from app.workers.queue_manager import job_set as _js
        _js(user_id, "fill_years", "ejecutando", "Carátulas, sinopsis y años que faltan (fichas y bibliografías)…")
        from app.services.book_identifier import enrich_work, download_cover, edition_info, find_author_info, cover_by_isbn
        from app.workers.queue_manager import _r
        async for db in get_user_db(user_id):
            books = (await db.execute(select(Book))).scalars().all()
            cache, n_books, n_bib = {}, 0, 0
            r = _r()

            async def work(title, author, isbn):
                k = (title or "").lower().strip() + "|" + (author or "").lower().strip()
                if k not in cache:
                    try:
                        cache[k] = await enrich_work(title, author, isbn)
                    except Exception as e:
                        print(f"[ENRIQUECER] {title}: {e}")
                        cache[k] = {}
                    await asyncio.sleep(2)
                return cache[k]

            # 0) Foto de cada autor (Wikipedia): una búsqueda por autor, reintento a los 30 días si no había
            fotografiados = set()
            for b in books:
                a = (b.author or "").strip()
                if not a or a.lower() in fotografiados or (b.author_photo and b.author_years) or (b.author_photo == "" and b.author_years):
                    continue
                fotografiados.add(a.lower())
                if b.author_photo == "" and r.get(f"btq:{user_id}:foto:{a.lower()}"):
                    continue
                info = await find_author_info(a)
                r.set(f"btq:{user_id}:foto:{a.lower()}", "1", ex=30 * 86400)
                for x in books:
                    if (x.author or "").strip().lower() == a.lower():
                        x.author_photo = info.get("photo", "")
                        if info.get("years"):
                            x.author_years = info["years"]
                await db.commit()
                await asyncio.sleep(1)

            # 0b) Idioma real de las fichas que no lo tienen (Open Library, por ISBN): sirve para separar las ediciones en otros idiomas
            hechas = 0
            for b in books:
                if b.language or not b.isbn or getattr(b, "shared_by_user_id", None) is not None or hechas >= 150:
                    continue
                if r.get(f"btq:{user_id}:lang:{b.id}"):
                    continue
                r.set(f"btq:{user_id}:lang:{b.id}", "1", ex=14 * 86400)
                info = await edition_info(b.isbn)
                await asyncio.sleep(1)
                hechas += 1
                if info.get("lang"):
                    b.language = info["lang"]
                    await db.commit()

            # 1) Libros y fichas: año, carátula y sinopsis que falten (se reintenta como mucho cada día por libro)
            for b in books:
                if getattr(b, "shared_by_user_id", None) is not None:
                    continue
                falta_portada = not b.cover_url and not b.cover_local
                if b.year and not falta_portada and b.synopsis:
                    continue
                tried = f"btq:{user_id}:enr:{b.id}"
                if r.get(tried):
                    continue
                r.set(tried, "1", ex=86400)
                cu = await cover_by_isbn(b.isbn) if (falta_portada and b.isbn) else ""   # por ISBN: la vía más rápida y fiable
                if cu and b.year and b.synopsis:
                    d = {"cover_url": cu}                    # ya no falta nada más: no hace falta buscar por título
                else:
                    d = await work(b.title, b.author, b.isbn)
                    if cu and not d.get("cover_url"):
                        d = {**d, "cover_url": cu}
                cambiado = False
                if d.get("year") and not b.year:
                    b.year, cambiado = d["year"], True
                    n_books += 1
                if d.get("isbn") and not b.isbn:
                    b.isbn, cambiado = d["isbn"], True
                if not b.synopsis and d.get("synopsis"):
                    b.synopsis, cambiado = d["synopsis"], True
                if falta_portada and d.get("cover_url"):
                    b.cover_url, cambiado = d["cover_url"], True
                    try:
                        local = await download_cover(d["cover_url"], os.path.join(settings.COVERS_DIR, user_id), b.id)
                        if local:
                            b.cover_local = local
                    except Exception as e:
                        print(f"[ENRIQUECER] Carátula de «{b.title}»: {e}")
                if cambiado:
                    await db.commit()

            # 2) Obras de las bibliografías: carátula, sinopsis y año que falten (como mucho 25 por autor y pasada)
            hechos = set()
            for b in books:
                bib = b.author_bibliography
                if not bib or (b.author or "").lower() in hechos:
                    continue
                hechos.add((b.author or "").lower())
                cambiado, nueva, intentos = False, [], 0
                for e in bib:
                    # Edición por ISBN: idioma y título reales. Las ediciones en otro idioma se marcan (`foreign`) y conservan su
                    # título de verdad (un título «traducido» por la IA era inventado: «La sirena» era la edición finesa de «La red púrpura»)
                    if isinstance(e, dict) and e.get("isbn") and "edlang" not in e:
                        info = await edition_info(e["isbn"])
                        await asyncio.sleep(1)
                        e = dict(e)
                        e["edlang"] = info.get("lang", "")
                        if info.get("lang") and info["lang"] not in ("spa", "cat", "glg", "eus", "eng"):
                            e["foreign"] = True
                            if info.get("title") and info["title"] != e.get("title"):
                                e["aliases"] = sorted(set(e.get("aliases") or []) | {e["title"]})
                                e["title"] = info["title"]
                            if info.get("year") and not e.get("year"):
                                e["year"] = info["year"]
                        cambiado = True
                    if (isinstance(e, dict) and e.get("title") and not e.get("foreign")
                            and not (e.get("year") and e.get("cover_url") and e.get("synopsis"))
                            and intentos < 60 and not r.get(f"btq:{user_id}:enrb:{(b.author or '').lower()}|{e['title'].lower()}")):
                        r.set(f"btq:{user_id}:enrb:{(b.author or '').lower()}|{e['title'].lower()}", "1", ex=7 * 86400)
                        intentos += 1
                        d = await work(e["title"], b.author, e.get("isbn"))
                        nuevo = dict(e)
                        for k in ("year", "cover_url", "synopsis", "isbn"):
                            if d.get(k) and not nuevo.get(k):
                                nuevo[k] = d[k]
                                cambiado = True
                        if nuevo.get("year") and not e.get("year"):
                            n_bib += 1
                        e = nuevo
                    nueva.append(e)
                if cambiado:
                    for same in books:
                        if (same.author or "").lower() == (b.author or "").lower():
                            same.author_bibliography = nueva
                    await db.commit()
            print(f"[ENRIQUECER] Libros completados: {n_books}; obras de bibliografías con año nuevo: {n_bib}")
            _js(user_id, "fill_years", "ejecutando", f"Limpieza de bibliografías pendientes… (fichas completadas: {n_books})")

            # Bibliografías con obras aún sin unificar (ediciones y traducciones frente a tu biblioteca)
            from app.services.biblio_dedupe import reconcile, RC_VERSION
            from app.services.ai_analyzer import _call_ai
            keys = await _get_user_api_keys(user_id)
            vistos = set()
            for b in books:
                a = (b.author or "").lower()
                bib = b.author_bibliography
                if not bib or a in vistos or all(isinstance(e, dict) and e.get("rc") == RC_VERSION for e in bib):
                    continue
                vistos.add(a)
                mios = [x.title for x in books if (x.author or "").lower() == a]
                st = {"ok": True}
                try:
                    limpia = await reconcile(bib, mios, b.author, _call_ai, api_keys=keys, status=st)
                    if limpia:
                        for x in books:
                            if (x.author or "").lower() == a:
                                x.author_bibliography = limpia
                        await db.commit()
                except Exception as e:
                    print(f"[WORKER] Limpieza de la bibliografía de {b.author}: {e}")
            _js(user_id, "fill_years", "terminado", "Carátulas, sinopsis y años completados en esta pasada")
    return run_async(_fy())


@celery_app.task(name="fix_authors_task", bind=True)
def fix_authors_task(self, user_id: str):
    """
    Arregla los autores: foto y años de vida, idioma de las fichas, idioma real de las ediciones de cada bibliografía (las que son
    de otro idioma se marcan y recuperan su título real) y bibliografías limpias (repetidos, antologías, traducciones con la IA).
    Es lo que hace el botón «Noche de trabajo» con los autores, antes de completar carátulas y años.
    """
    if _esperar_cola_de_libros(self, user_id, "fix_authors"):
        return

    async def _fa():
        pendiente_ia = False
        from app.workers.queue_manager import job_set
        job_set(user_id, "fix_authors", "ejecutando", "Foto y años de vida de los autores…")
        from app.services.book_identifier import edition_info, find_author_info
        from app.services.biblio_dedupe import reconcile, RC_VERSION
        from app.services.ai_analyzer import _call_ai
        from app.workers.queue_manager import _r
        async for db in get_user_db(user_id):
            books = (await db.execute(select(Book))).scalars().all()
            r = _r()
            # 1) Foto y años de vida (Wikipedia)
            vistos = set()
            for b in books:
                a = (b.author or "").strip()
                if not a or a.lower() in vistos or (b.author_photo and b.author_years):
                    continue
                vistos.add(a.lower())
                if r.get(f"btq:{user_id}:foto2:{a.lower()}"):
                    continue
                info = await find_author_info(a)
                r.set(f"btq:{user_id}:foto2:{a.lower()}", "1", ex=7 * 86400)
                for x in books:
                    if (x.author or "").strip().lower() == a.lower():
                        if info.get("photo") or not x.author_photo:
                            x.author_photo = info.get("photo", "")
                        if info.get("years"):
                            x.author_years = info["years"]
                await db.commit()
                await asyncio.sleep(1)
            # 2) Idioma de las fichas (por ISBN, Open Library)
            job_set(user_id, "fix_authors", "ejecutando", "Idioma de las fichas…")
            for b in books:
                if b.language or not b.isbn or getattr(b, "shared_by_user_id", None) is not None:
                    continue
                if r.get(f"btq:{user_id}:lang:{b.id}"):
                    continue
                r.set(f"btq:{user_id}:lang:{b.id}", "1", ex=14 * 86400)
                info = await edition_info(b.isbn)
                await asyncio.sleep(1)
                if info.get("lang"):
                    b.language = info["lang"]
                    await db.commit()
            # 3) Idioma real de las ediciones de cada bibliografía
            job_set(user_id, "fix_authors", "ejecutando", "Idioma de las ediciones de cada bibliografía…")
            hechos = set()
            for b in books:
                a = (b.author or "").lower()
                bib = b.author_bibliography
                if not bib or a in hechos:
                    continue
                hechos.add(a)
                cambiado, nueva = False, []
                for e in bib:
                    if isinstance(e, dict) and e.get("isbn") and "edlang" not in e:
                        info = await edition_info(e["isbn"])
                        await asyncio.sleep(1)
                        e = dict(e)
                        e["edlang"] = info.get("lang", "")
                        if info.get("lang") and info["lang"] not in ("spa", "cat", "glg", "eus", "eng"):
                            e["foreign"] = True
                            if info.get("title") and info["title"] != e.get("title"):
                                e["aliases"] = sorted(set(e.get("aliases") or []) | {e["title"]})
                                e["title"] = info["title"]
                            if info.get("year") and not e.get("year"):
                                e["year"] = info["year"]
                        cambiado = True
                    nueva.append(e)
                if cambiado:
                    for x in books:
                        if (x.author or "").lower() == a:
                            x.author_bibliography = nueva
                    await db.commit()
            # 4) Bibliografías limpias (con la IA; si no hay cuota se reintenta en la próxima pasada)
            job_set(user_id, "fix_authors", "ejecutando", "Limpieza de las bibliografías con la IA (repetidos y traducciones)…")
            keys = await _get_user_api_keys(user_id)
            hechos = set()
            for b in books:
                a = (b.author or "").lower()
                bib = b.author_bibliography
                if not bib or a in hechos or all(isinstance(e, dict) and e.get("rc") == RC_VERSION for e in bib):
                    continue
                hechos.add(a)
                mios = [{"title": x.title, "year": x.year, "language": x.language} for x in books if (x.author or "").lower() == a]
                st = {"ok": True}
                try:
                    limpia = await reconcile(bib, mios, b.author, _call_ai, api_keys=keys, status=st)
                    if limpia:
                        for x in books:
                            if (x.author or "").lower() == a:
                                x.author_bibliography = limpia
                        await db.commit()
                except Exception as e:
                    st["ok"] = False
                    print(f"[WORKER] Arreglo de la bibliografía de {b.author}: {e}")
                if not st["ok"]:
                    pendiente_ia = True     # la IA no respondió (p. ej. sin cuota): este autor queda para el siguiente intento
            print("[AUTORES] Arreglo de autores: " + ("pendiente de la IA" if pendiente_ia else "terminado"))
        return pendiente_ia

    pendiente = run_async(_fa())
    if not pendiente:
        from app.workers.queue_manager import job_set
        job_set(user_id, "fix_authors", "terminado", "Autores arreglados")
    if pendiente:
        # Sin cuota de IA el trabajo se queda EN ESPERA y se reintenta solo (hasta que vuelva la cuota), con el mismo sistema que las
        # fases de análisis: espera hasta el reinicio de la cuota y, si no se sabe, esperas crecientes de 2 a 30 minutos
        from app.services.ai_analyzer import segundos_hasta_cuota
        espera = max(segundos_hasta_cuota(), min(1800, 120 * (self.request.retries + 1)))
        print(f"[AUTORES] Sin cuota de IA: reintento en {espera}s (reintento {self.request.retries + 1})")
        from app.workers.queue_manager import job_set
        job_set(user_id, "fix_authors", "esperando cuota", "La IA no tiene cuota: la limpieza de bibliografías espera a que vuelva",
                reintento_ts=time.time() + espera, reintentos=self.request.retries + 1)
        raise self.retry(countdown=espera, max_retries=200)
