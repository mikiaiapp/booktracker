from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, Header, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc
from pydantic import BaseModel
from typing import Optional, List
import os
import uuid
import base64
import binascii
import hashlib
import io
import aiofiles

from app.core.config import settings
from app.core.security import get_current_user
from app.core.database import get_user_db, get_global_db
from app.models.user import User
from app.models.book import Book, Chapter, Character, BookPart

router = APIRouter()


async def get_db(current_user: User = Depends(get_current_user)):
    async for session in get_user_db(current_user.id):
        yield session


def _normalize_title(t: str) -> str:
    """Normaliza título para comparación: minúsculas, sin subtítulos ni artículos."""
    import re
    t = t.lower().strip()
    t = t.split(':')[0].split(' / ')[0]
    t = re.sub(r'\s*\([^)]*\)', '', t)
    t = re.sub(r'\b(novela|roman|novel|libro)\b', '', t, flags=re.IGNORECASE)
    t = re.sub(r'^(el|la|los|las|un|una|the|a|an|le|les|der|die|das)\s+', '', t.strip())
    return re.sub(r'\s+', ' ', t).strip()


def _isbn_base(isbn: str) -> str:
    """Primeros 9 dígitos del ISBN-13 = misma obra, distintas ediciones."""
    digits = ''.join(c for c in (isbn or '') if c.isdigit())
    return digits[:9] if len(digits) >= 9 else digits


def _normalize_author_words(name: str) -> set:
    import re
    stop = {'i', 'y', 'de', 'del', 'la', 'el', 'von', 'van', 'di', 'da', 'du', 'le'}
    clean = re.sub(r'[^\w\s]', ' ', name.strip(), flags=re.UNICODE)
    return {w.lower() for w in clean.split() if w.lower() not in stop and len(w) > 1}


def _is_name_inversion(name_a: str, name_b: str) -> bool:
    import re
    clean = lambda s: set(re.sub(r'[^\w\s]', ' ', s.strip(), flags=re.UNICODE).lower().split())
    words_a = clean(name_a)
    words_b = clean(name_b)
    return len(words_a) >= 2 and words_a == words_b


async def _find_existing_book(db, title: str, author: str, isbn: str, exclude_id: str = None):
    """
    Busca si ya existe un libro en la BD con el mismo ISBN o título+autor.
    Retorna el libro encontrado o None.
    """
    from sqlalchemy import select

    # 1. Match por ISBN (siempre es la prueba más robusta)
    if isbn:
        isbn_b = _isbn_base(isbn)
        result = await db.execute(select(Book).where(Book.isbn == isbn))
        b = result.scalar_one_or_none()
        if b and (not exclude_id or b.id != exclude_id):
            return b
        
        # También buscar por ISBN base
        if isbn_b:
            result = await db.execute(select(Book).where(Book.isbn.like(f"{isbn_b}%")))
            all_isbn_matches = result.scalars().all()
            for b in all_isbn_matches:
                if not exclude_id or b.id != exclude_id:
                    return b

    # 2. Match por Título + Autor
    if title and author:
        norm_title = _normalize_title(title)
        author_words = _normalize_author_words(author)

        result = await db.execute(select(Book).where(Book.id != exclude_id if exclude_id else True))
        all_books = result.scalars().all()

        for b in all_books:
            if b.title and _normalize_title(b.title) == norm_title:
                # Comprobar si el autor coincide
                if b.author:
                    if b.author == author: return b
                    if _is_name_inversion(b.author, author): return b
                    bw = _normalize_author_words(b.author)
                    if bw and author_words and len(bw & author_words) >= 2:
                        return b
    
    return None


# ── Upload book ───────────────────────────────────────────────────────────────
@router.post("/upload", status_code=201)
async def upload_book(
    file: UploadFile = File(...),
    force: bool = False,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await _register_upload(file, current_user, db, allow_duplicate=force)


class ShortcutUpload(BaseModel):
    filename: str = ""
    base64Data: str


@router.post("/shortcut-upload", status_code=201)
async def shortcut_upload(
    data: ShortcutUpload,
    authorization: str = Header(""),
    global_db: AsyncSession = Depends(get_global_db),
):
    """Alta de un libro desde el atajo del iPhone (hoja de compartir).
    La respuesta lleva siempre «mensaje», que el atajo enseña tal cual."""
    try:
        result = await _shortcut_register(data, authorization, global_db)
    except HTTPException as e:
        return JSONResponse({"detail": e.detail, "mensaje": e.detail}, status_code=e.status_code)
    return {**result, "mensaje": "Libro subido ✅"}


async def _shortcut_register(data: ShortcutUpload, authorization: str, global_db: AsyncSession):
    user = None
    token = authorization.removeprefix("Bearer ").strip()
    if token:
        result = await global_db.execute(select(User).where(User.shortcut_token == token))
        user = result.scalar_one_or_none()
    if not user or not user.is_active:
        raise HTTPException(401, "Clave del atajo no válida")

    try:
        # Atajos puede partir el Base64 en líneas
        content = base64.b64decode("".join(data.base64Data.split()), validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(400, "El archivo no ha llegado en Base64 válido")
    if not content:
        raise HTTPException(400, "El archivo está vacío")

    # iOS suele mandar el nombre sin extensión: se deduce de la cabecera del fichero
    name = os.path.basename(data.filename.strip()) or "Libro compartido"
    if not name.lower().endswith((".pdf", ".epub")):
        if content.startswith(b"%PDF"):
            name += ".pdf"
        elif content.startswith(b"PK") and b"application/epub+zip" in content[:200]:
            name += ".epub"
        else:
            raise HTTPException(400, "Solo se admiten archivos PDF y EPUB")

    file = UploadFile(file=io.BytesIO(content), filename=name)
    async for db in get_user_db(user.id):
        return await _register_upload(file, user, db)


def _norm_titulo(s: str) -> str:
    import re, unicodedata
    s = "".join(c for c in unicodedata.normalize("NFD", (s or "").lower()) if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


async def _buscar_duplicado(db: AsyncSession, content: bytes, filename: str, digest: str):
    """Libro ya existente con el mismo archivo (hash) o el mismo título; (libro, motivo) o (None, None)."""
    libros = (await db.execute(select(Book).where(Book.status != "shell"))).scalars().all()
    for b in libros:
        if b.file_hash == digest:
            return b, "el mismo archivo"
    for b in libros:   # libros subidos antes de guardar el hash: se compara el contenido si el tamaño coincide
        if not b.file_hash and b.file_size == len(content) and b.file_path and os.path.exists(b.file_path):
            try:
                with open(b.file_path, "rb") as f:
                    if hashlib.sha256(f.read()).hexdigest() == digest:
                        b.file_hash = digest
                        await db.commit()
                        return b, "el mismo archivo"
            except OSError:
                continue
    t = _norm_titulo(filename.rsplit(".", 1)[0])
    if len(t) >= 6:
        for b in libros:
            if _norm_titulo(b.title) == t:
                return b, "el mismo título"
    return None, None


async def _register_upload(file: UploadFile, current_user: User, db: AsyncSession, allow_duplicate: bool = False):
    # Validate file type
    print(f"[API] Iniciando subida de: {file.filename}")
    if not file.filename:
        raise HTTPException(400, "Nombre de archivo no válido")
    
    ext = file.filename.rsplit(".", 1)[-1].lower()
    if ext not in ("pdf", "epub"):
        raise HTTPException(400, "Solo se admiten archivos PDF y EPUB")

    def sanitize_title(title: str) -> str:
        import re
        # Quitar caracteres que no sean alfanuméricos, espacios, puntos o guiones
        s = re.sub(r'[^\w\s\.-]', '', title).strip()
        return s[:150] or "Libro sin titulo"

    try:
        content = await file.read()
        print(f"[API] Archivo leido: {len(content)} bytes")
    except Exception as e:
        print(f"[API] Error al leer archivo: {e}")
        raise HTTPException(500, f"Error al leer el archivo: {e}")

    digest = hashlib.sha256(content).hexdigest()
    if not allow_duplicate:
        dup, motivo = await _buscar_duplicado(db, content, file.filename, digest)
        if dup:
            raise HTTPException(409, f"Ya tienes «{dup.title}» en tu biblioteca ({motivo}). No se ha subido para no gastar cuota de IA.")

    shell_book = None
    book_id = str(uuid.uuid4())
    filename = f"{book_id}.{ext}"
    user_dir = os.path.join(settings.UPLOADS_DIR, current_user.id)
    
    try:
        os.makedirs(user_dir, exist_ok=True)
        file_path = os.path.join(user_dir, filename)
        async with aiofiles.open(file_path, "wb") as f:
            await f.write(content)
        print(f"[API] Archivo guardado en: {file_path}")
    except Exception as e:
        print(f"[API] Error al guardar archivo: {e}")
        raise HTTPException(500, f"Error al guardar disco: {e}")

    try:
        base_title = sanitize_title(file.filename.rsplit(".", 1)[0])
        book = Book(
            id=book_id,
            title=base_title,
            file_path=file_path,
            file_type=ext,
            file_size=len(content),
            file_hash=digest,
            status="uploaded",
        )
        db.add(book)
        await db.commit()
        await db.refresh(book)
        print(f"[API] Libro registrado en DB: {book.id}")
    except Exception as e:
        print(f"[API] Error DB: {e}")
        raise HTTPException(500, f"Error base de datos: {e}")

    # Encolar en la cola serializada
    try:
        book.status = "queued"
        await db.commit()
        
        from app.workers.queue_manager import enqueue as q_enqueue
        q_enqueue(current_user.id, book.id, book.title, ["1", "2", "3", "4", "5", "6"])
        print(f"[API] Libro encolado con éxito (F1-F6)")
    except Exception as e:
        print(f"[API] Error al encolar: {e}")

    return {"id": book.id, "status": "queued", "task_id": None}



# ── List books ────────────────────────────────────────────────────────────────
@router.get("/")
async def list_books(
    response: Response,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    from sqlalchemy import func
    result = await db.execute(select(Book).order_by(desc(Book.year).nulls_last(), Book.created_at.desc()))   # más moderno primero
    books = result.scalars().all()
    
    # Conteo de capítulos y personajes
    from app.models.book import Chapter, Character
    
    # Optimizamos: Solo consultamos estados para los libros que no son 'shell'
    real_book_ids = [b.id for b in books if b.status != "shell"]
    
    ch_counts = {}
    if real_book_ids:
        ch_counts_res = await db.execute(
            select(Chapter.book_id, func.count(Chapter.id))
            .where(Chapter.book_id.in_(real_book_ids))
            .group_by(Chapter.book_id)
        )
        ch_counts = {r[0]: r[1] for r in ch_counts_res.all()}

    # Capítulos que aún NO están resumidos (ni saltados por no tener texto): la fase 3 no está hecha mientras haya alguno
    from sqlalchemy import or_, and_
    missing3 = {}
    if real_book_ids:
        m_res = await db.execute(
            select(Chapter.book_id, func.count(Chapter.id))
            .where(
                Chapter.book_id.in_(real_book_ids),
                func.length(func.coalesce(Chapter.raw_text, "")) >= 200,   # lo que no tiene texto (portadas, «info.xhtml») no se resume
                or_(
                    Chapter.summary_status == "error",
                    and_(
                        Chapter.summary_status.notin_(["done", "skipped"]),
                        or_(Chapter.summary.is_(None), func.length(Chapter.summary) <= 50),
                    ),
                ),
            )
            .group_by(Chapter.book_id)
        )
        missing3 = {r[0]: r[1] for r in m_res.all()}

    char_counts = {}
    if real_book_ids:
        char_counts_res = await db.execute(
            select(Character.book_id, func.count(Character.id))
            .where(Character.book_id.in_(real_book_ids))
            .group_by(Character.book_id)
        )
        char_counts = {r[0]: r[1] for r in char_counts_res.all()}

    response = []
    for b in books:
        # FILTRO ABSOLUTO: Si no tiene archivo físico real, NO es un libro de la biblioteca personal
        is_shared = getattr(b, 'shared_by_user_id', None) is not None
        is_shell = b.status == "shell"
        no_file = not b.file_path or b.file_path.lower() in ("none", "", "null")
        if is_shell or (no_file and not is_shared):
            continue

        # Detectar si el libro está realmente en proceso
        is_analyzing = b.status in ("queued", "identifying", "analyzing", "structuring", "summarizing")
        
        # Detección inteligente de fases (para libros antiguos con banderas desincronizadas)
        p1_done = b.phase1_done or (b.title and b.author and b.status != "shell")
        has_chapters = ch_counts.get(b.id, 0) > 0
        p2_done = b.phase2_done or has_chapters
        # Resúmenes: hechos solo si TODOS los capítulos con texto están resumidos (antes bastaba con que hubiera capítulos)
        p3_done = has_chapters and missing3.get(b.id, 0) == 0
        p4_done = b.phase4_done or (char_counts.get(b.id, 0) > 0)
        p5_done = b.phase5_done or (b.global_summary and len(b.global_summary) > 50) or (b.mindmap_data and len(str(b.mindmap_data)) > 50)
        p6_done = b.phase6_done or (b.podcast_audio_path is not None)

        # Estado global calculado (Riguroso: todas las fases deben estar OK)
        is_complete = p1_done and p2_done and p3_done and p4_done and p5_done and p6_done
        
        status = b.status
        if is_complete:
            status = "complete"
        elif is_analyzing:
            status = "analyzing"
        else:
            # Si no está analizando ni está completo, pero tiene algo hecho (o es un libro real), está "a medias"
            status = "incomplete"

        response.append({
            "id": b.id, "title": b.title, "author": b.author,
            "cover_local": b.cover_local, "cover_url": b.cover_url,
            "isbn": b.isbn, "status": status,
            "read_status": b.read_status, "rating": b.rating,
            "phase1_done": p1_done, "phase2_done": p2_done,
            "phase3_done": p3_done, "phase4_done": p4_done,
            "phase5_done": p5_done, "phase6_done": p6_done,
            "has_global_summary": bool(b.global_summary and len(b.global_summary) > 50),
            "has_mindmap": bool(b.mindmap_data and len(str(b.mindmap_data)) > 50),
            "created_at": b.created_at, "year": getattr(b, "year", None),
            "has_chapters": has_chapters,
            "has_characters": char_counts.get(b.id, 0) > 0,
            "is_shared": is_shared,
            "shared_by_user_id": getattr(b, 'shared_by_user_id', None),
            "owner_username": getattr(b, 'owner_username', None),
        })
    
    return response


# ── Book detail ───────────────────────────────────────────────
@router.get("/{book_id}")
async def get_book(
    book_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        # 1. Obtener el libro base en la BD del usuario actual
        result = await db.execute(select(Book).where(Book.id == book_id))
        book = result.scalar_one_or_none()
        
        if not book:
            # Fallback silencioso ID
            all_b_res = await db.execute(select(Book))
            for b in all_b_res.scalars().all():
                if str(b.id).strip().lower() == str(book_id).strip().lower():
                    book = b
                    break
        
        if not book:
            raise HTTPException(404, f"Book {book_id} not found")
        
        # Variables de compartición
        is_shared = bool(getattr(book, 'shared_by_user_id', None) and getattr(book, 'original_book_id', None))
        shared_by_user_id = getattr(book, 'shared_by_user_id', None)
        original_book_id = getattr(book, 'original_book_id', None)
        owner_username = getattr(book, 'owner_username', None)
        
        print(f"[API] Cargando detalle libro: {book.title} (Compartido: {is_shared})")

        orig_book = book
        chapters = []
        characters = []
        other_books = []

        if is_shared:
            # Cargar los datos desde la BD del propietario
            try:
                async for owner_db in get_user_db(shared_by_user_id):
                    orig_result = await owner_db.execute(select(Book).where(Book.id == original_book_id))
                    loaded_orig = orig_result.scalar_one_or_none()
                    if loaded_orig:
                        orig_book = loaded_orig

                    # 2. Capítulos del propietario
                    ch_result = await owner_db.execute(select(Chapter).where(Chapter.book_id == original_book_id).order_by(Chapter.order))
                    chapters = ch_result.scalars().all()

                    # 3. Personajes del propietario
                    char_result = await owner_db.execute(select(Character).where(Character.book_id == original_book_id))
                    characters = char_result.scalars().all()

                    # 4. Otros libros del autor del propietario
                    if orig_book.author:
                        from sqlalchemy import desc
                        others_result = await owner_db.execute(
                            select(Book)
                            .where(Book.author == orig_book.author, Book.id != original_book_id)
                            .order_by(desc(Book.year).nulls_last(), Book.title)
                        )
                        for b in others_result.scalars().all():
                            try:
                                # Omitir libros que son compartidos en su biblioteca
                                if getattr(b, 'shared_by_user_id', None) is not None:
                                    continue
                                other_books.append({
                                    "id": b.id, "title": b.title, "isbn": b.isbn,
                                    "cover_local": b.cover_local, "year": b.year,
                                    "status": b.status, 
                                    "phase3_done": getattr(b, 'phase3_done', False),
                                    "synopsis": b.synopsis,
                                })
                            except Exception: continue
                    break
            except Exception as e:
                print(f"[API ERROR] get_book: could not fetch from owner_db: {e}")
                # Fallback al libro local si la BD del propietario no está accesible
                orig_book = book
        else:
            # 2. Capítulos propios
            ch_result = await db.execute(select(Chapter).where(Chapter.book_id == book_id).order_by(Chapter.order))
            chapters = ch_result.scalars().all()

            # 3. Personajes propios
            char_result = await db.execute(select(Character).where(Character.book_id == book_id))
            characters = char_result.scalars().all()

            # 4. Otros libros del autor propios
            if book.author:
                from sqlalchemy import desc
                others_result = await db.execute(
                    select(Book)
                    .where(Book.author == book.author, Book.id != book_id)
                    .order_by(desc(Book.year).nulls_last(), Book.title)
                )
                for b in others_result.scalars().all():
                    try:
                        if getattr(b, 'shared_by_user_id', None) is not None:
                            continue
                        other_books.append({
                            "id": b.id, "title": b.title, "isbn": b.isbn,
                            "cover_local": b.cover_local, "year": b.year,
                            "status": b.status, 
                            "phase3_done": getattr(b, 'phase3_done', False),
                            "synopsis": b.synopsis,
                        })
                    except Exception: continue

        def _safe_json(val, default=[]):
            if not val: return default
            if isinstance(val, (list, dict)): return val
            try:
                import json
                return json.loads(val)
            except: return default

        # Lectura sin spoilers: solo se sirve lo que hay hasta el último capítulo leído
        lim = getattr(book, "read_upto", None)
        sin_spoilers = lim is not None
        if sin_spoilers:
            chapters_out = []
            for c in chapters:
                bloqueado = c.order > lim
                chapters_out.append({
                    "id": c.id, "title": c.title, "order": c.order,
                    "summary": "" if bloqueado else (c.summary or ""), "summary_status": c.summary_status,
                    "key_events": [] if bloqueado else _safe_json(c.key_events, []), "locked": bloqueado,
                })
            # un personaje solo se muestra si aparece en un capítulo ya leído; su ficha completa revelaría el final
            leidos = " ".join(((c.raw_text or "") + " " + (c.summary or "")).lower() for c in chapters if c.order <= lim)
            characters_out = []
            for c in characters:
                nombre = (c.name or "").lower().strip()
                if nombre and nombre.split()[0] in leidos:
                    characters_out.append({
                        "id": c.id, "name": c.name, "role": c.role, "description": c.description,
                        "personality": c.personality, "arc": "", "relationships": {}, "key_moments": [], "quotes": [],
                        "spoiler_limited": True,
                    })
        else:
            chapters_out = [
                {
                    "id": c.id, "title": c.title, "order": c.order,
                    "summary": c.summary or "", "summary_status": c.summary_status,
                    "key_events": _safe_json(c.key_events, [])
                }
                for c in chapters
            ]
            characters_out = [
                {
                    "id": c.id, "name": c.name, "role": c.role,
                    "description": c.description, "personality": c.personality,
                    "arc": c.arc, "relationships": _safe_json(c.relationships, {}),
                    "key_moments": _safe_json(c.key_moments, []),
                    "quotes": _safe_json(c.quotes, [])
                }
                for c in characters
            ]

        return {
            "book": {
                "id": book.id,
                "title": orig_book.title,
                "author": orig_book.author,
                "isbn": orig_book.isbn,
                "synopsis": orig_book.synopsis or "",
                "author_bio": orig_book.author_bio or "",
                "genre": orig_book.genre or "",
                "year": orig_book.year,
                "status": orig_book.status,
                "phase1_done": orig_book.phase1_done,
                "phase2_done": orig_book.phase2_done,
                "phase3_done": orig_book.phase3_done,
                "phase4_done": orig_book.phase4_done,
                "phase5_done": orig_book.phase5_done,
                "phase6_done": orig_book.phase6_done,
                "read_upto": lim,
                "global_summary": "" if sin_spoilers else (orig_book.global_summary or ""),
                "mindmap_data": {"center": orig_book.title, "branches": []} if sin_spoilers else _safe_json(orig_book.mindmap_data, {"center": orig_book.title, "branches": []}),
                "podcast_script": "" if sin_spoilers else (orig_book.podcast_script or ""),
                "podcast_audio_path": "" if sin_spoilers else (orig_book.podcast_audio_path or ""),
                "podcast_duration": orig_book.podcast_duration or (int(len(orig_book.podcast_script.split()) / 2.5) if orig_book.podcast_script else 0),
                "has_file": bool(orig_book.file_path) if not is_shared else False,
                "file_type": orig_book.file_type,
                "cover_local": orig_book.cover_local,
                # Local reading progress and notes
                "read_status": book.read_status,
                "rating": book.rating,
                "notes": book.notes or "",
                "playback_state": _safe_json(book.playback_state, {}),
                # Sharing metadata
                "is_shared": is_shared,
                "shared_by_user_id": shared_by_user_id,
                "owner_username": owner_username,
                "original_book_id": original_book_id,
            },
            "chapters": chapters_out,
            "characters": characters_out,
            "others": other_books
        }
    except HTTPException:
        raise
    except Exception as e:
        print(f"[API ERROR] get_book({book_id}): {str(e)}")
        import traceback
        traceback.print_exc()
        raise HTTPException(500, f"Error cargando detalle del libro: {str(e)}")


# ── Lectura sin spoilers ──────────────────────────────────────────────────────
class ReadingProgressRequest(BaseModel):
    read_upto: Optional[int] = None   # «order» del último capítulo leído (desde 0); null = sin límite


@router.put("/{book_id}/reading-progress")
async def set_reading_progress(
    book_id: str,
    req: ReadingProgressRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    book = (await db.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
    if not book:
        raise HTTPException(404, "Book not found")
    book.read_upto = None if req.read_upto is None or req.read_upto < 0 else req.read_upto
    await db.commit()
    return {"read_upto": book.read_upto}


# ── Update reading status ─────────────────────────────────────────────────────
class UpdateBookRequest(BaseModel):
    read_status: Optional[str] = None
    rating: Optional[float] = None
    notes: Optional[str] = None
    playback_state: Optional[dict] = None


@router.patch("/{book_id}")
async def update_book(
    book_id: str,
    req: UpdateBookRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Book).where(Book.id == book_id))
    book = result.scalar_one_or_none()
    if not book:
        # Fallback para libros compartidos donde book_id pudiera ser original_book_id o variar en mayúsculas/minúsculas
        all_b_res = await db.execute(select(Book))
        for b in all_b_res.scalars().all():
            if str(b.id).strip().lower() == str(book_id).strip().lower() or (getattr(b, 'original_book_id', None) and str(b.original_book_id).strip().lower() == str(book_id).strip().lower()):
                book = b
                break
    if not book:
        raise HTTPException(404, "Book not found")

    if req.read_status is not None:
        book.read_status = req.read_status
    if req.rating is not None:
        book.rating = req.rating
    if req.notes is not None:
        book.notes = req.notes
    if req.playback_state is not None:
        book.playback_state = req.playback_state

    await db.commit()
    return {"ok": True}


# ── Actualizar portada ────────────────────────────────────────
@router.patch("/{book_id}/cover")
async def update_cover(
    book_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Guarda una cover_url elegida por el usuario y descarga la imagen localmente."""
    body = await request.json()
    cover_url = body.get("cover_url", "").strip()
    if not cover_url:
        raise HTTPException(400, "cover_url requerida")

    result = await db.execute(select(Book).where(Book.id == book_id))
    book = result.scalar_one_or_none()
    if not book:
        raise HTTPException(404, "Book not found")

    book.cover_url = cover_url

    # Intentar descargar localmente
    try:
        from app.core.config import settings
        from app.services.book_identifier import download_cover
        covers_dir = os.path.join(settings.COVERS_DIR, current_user.id)
        old_cover = book.cover_local
        local = await download_cover(cover_url, covers_dir, book_id)
        if local:
            book.cover_local = local
            if old_cover and old_cover != local and os.path.exists(old_cover):
                try: os.remove(old_cover)
                except: pass
    except Exception as e:
        print(f"Cover download error: {e}")

    await db.commit()
    return {"ok": True, "cover_url": cover_url, "cover_local": book.cover_local}


# ── Delete book ───────────────────────────────────────────────────────────────
@router.delete("/{book_id}")
async def delete_book(
    book_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    global_db: AsyncSession = Depends(get_global_db),
):
    result = await db.execute(select(Book).where(Book.id == book_id))
    book = result.scalar_one_or_none()
    if not book:
        raise HTTPException(404, "Book not found")

    # Si es un libro compartido, simplemente borramos el enlace local de nuestra biblioteca
    if getattr(book, 'shared_by_user_id', None) is not None:
        await db.delete(book)
        await db.commit()
        return {"ok": True}

    author = book.author

    # Borrar archivo físico
    if book.file_path and os.path.exists(book.file_path):
        try: os.remove(book.file_path)
        except: pass
    
    # Borrar portada local si existe
    if book.cover_local and os.path.exists(book.cover_local):
        try: os.remove(book.cover_local)
        except: pass
    
    # Borrar audio del podcast si existe
    if book.podcast_audio_path and os.path.exists(book.podcast_audio_path):
        try: os.remove(book.podcast_audio_path)
        except: pass

    # Borrar registros relacionados (manualmente ya que no hay cascada en DB)
    from sqlalchemy import delete
    from app.models.book import Chapter, Character, AnalysisJob, ChatMessage
    from app.models.friendship import Friendship
    
    await db.execute(delete(Chapter).where(Chapter.book_id == book_id))
    await db.execute(delete(Character).where(Character.book_id == book_id))
    await db.execute(delete(AnalysisJob).where(AnalysisJob.book_id == book_id))
    await db.execute(delete(ChatMessage).where(ChatMessage.book_id == book_id))

    # Limpiar enlaces en las BDs de los amigos a los que se les compartió
    try:
        f_stmt = select(Friendship).where(
            and_(
                Friendship.status == "accepted",
                or_(Friendship.user_id == current_user.id, Friendship.friend_id == current_user.id)
            )
        )
        f_res = await global_db.execute(f_stmt)
        friendships = f_res.scalars().all()
        for f in friendships:
            friend_id = f.friend_id if f.user_id == current_user.id else f.user_id
            try:
                async for f_db in get_user_db(friend_id):
                    await f_db.execute(
                        delete(Book).where(
                            and_(Book.original_book_id == book_id, Book.shared_by_user_id == current_user.id)
                        )
                    )
                    await f_db.commit()
            except Exception as fe:
                print(f"[ERROR] Al propagar borrado de libro compartido en BD de amigo {friend_id}: {fe}")
    except Exception as ge:
        print(f"[ERROR] Al buscar amigos para propagar borrado de libro: {ge}")

    await db.delete(book)
    await db.commit()

    # Si el autor no tiene más libros analizados, borrar todos sus libros shell
    if author:
        analyzed = await db.execute(
            select(Book).where(
                Book.author == author,
                Book.phase3_done == True
            )
        )
        # Usamos .first() en lugar de .scalar_one_or_none() para evitar error si hay varios
        if not analyzed.first():
            shells = await db.execute(
                select(Book).where(
                    Book.author == author,
                    Book.status.in_(["shell", "shell_error", "identified", "uploaded"])
                )
            )
            for shell in shells.scalars().all():
                if shell.cover_local and os.path.exists(shell.cover_local):
                    try: os.remove(shell.cover_local)
                    except: pass
                await db.delete(shell)
            await db.commit()

    return {"ok": True}


# ── Subir portada desde archivo ──────────────────────────────
@router.post("/{book_id}/cover/upload")
async def upload_cover(
    book_id: str,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Sube una imagen desde el equipo del usuario como portada del libro.
    Acepta cualquier formato gráfico soportado por Pillow (JPEG, PNG, WebP,
    AVIF, HEIC, BMP, TIFF, GIF, ICO, TGA, PPM y más).
    """
    result = await db.execute(select(Book).where(Book.id == book_id))
    book = result.scalar_one_or_none()
    if not book:
        raise HTTPException(404, "Book not found")

    contents = await file.read()
    if len(contents) < 500:
        raise HTTPException(400, "El archivo es demasiado pequeño")

    try:
        from app.services.book_identifier import _bytes_to_jpeg
        from app.core.config import settings
        import time
        covers_dir = os.path.join(settings.COVERS_DIR, current_user.id)
        os.makedirs(covers_dir, exist_ok=True)
        filename = f"{book_id}_cover_{int(time.time())}.jpg"
        local_path = os.path.join(covers_dir, filename)

        try:
            jpeg_data = _bytes_to_jpeg(contents)
        except Exception as e:
            raise HTTPException(400, f"Formato de imagen no soportado: {e}")

        if len(jpeg_data) < 500:
            raise HTTPException(400, "La imagen no pudo procesarse correctamente")

        with open(local_path, "wb") as f:
            f.write(jpeg_data)

        old_cover = book.cover_local
        book.cover_local = local_path
        book.cover_url = None  # ya tenemos local, limpiar URL externa
        await db.commit()
        
        if old_cover and old_cover != local_path and os.path.exists(old_cover):
            try: os.remove(old_cover)
            except: pass
            
        return {"ok": True, "cover_local": local_path}

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"Error al guardar la imagen: {e}")


class CreateShellRequest(BaseModel):
    title: str
    author: Optional[str] = None
    isbn: Optional[str] = None
    year: Optional[int] = None
    cover_url: Optional[str] = None
    synopsis: Optional[str] = None


@router.post("/shell", status_code=201)
async def create_shell_book(
    req: CreateShellRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Crea una ficha de libro sin archivo — busca metadatos automáticamente."""

    # Comprobar duplicados por ISBN (si viene) o por título+autor
    existing = await _find_existing_book(db, req.title, req.author, req.isbn)
    if existing:
        raise HTTPException(400, "Este libro ya está en tu biblioteca")

    book_id = str(uuid.uuid4())
    book = Book(
        id=book_id,
        title=req.title,
        author=req.author,
        isbn=req.isbn,
        year=req.year,
        cover_url=req.cover_url,
        synopsis=req.synopsis,
        file_type=None,
        file_path=None,
        status="shell",          # sin archivo, solo ficha
        phase1_done=False,
    )
    db.add(book)
    await db.commit()

    # Lanzar búsqueda de metadatos en background
    from app.workers.tasks import fetch_shell_metadata
    fetch_shell_metadata.delay(current_user.id, book_id)

    return {"id": book_id, "status": "shell"}


# ── Subir PDF a ficha shell existente ─────────────────────────
@router.post("/{book_id}/upload-file", status_code=200)
async def upload_file_to_shell(
    book_id: str,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Sube un PDF/EPUB a una ficha shell para convertirla en libro analizable."""
    result = await db.execute(select(Book).where(Book.id == book_id))
    book = result.scalar_one_or_none()
    if not book:
        raise HTTPException(404, "Book not found")
    if book.status not in ("shell", "shell_error"):
        raise HTTPException(400, "Este libro ya tiene un archivo")

    ext = file.filename.rsplit(".", 1)[-1].lower()
    if ext not in ("pdf", "epub"):
        raise HTTPException(400, "Solo se admiten PDF y EPUB")

    filename = f"{book_id}.{ext}"
    user_dir = os.path.join(settings.UPLOADS_DIR, current_user.id)
    os.makedirs(user_dir, exist_ok=True)
    file_path = os.path.join(user_dir, filename)

    async with aiofiles.open(file_path, "wb") as f:
        content = await file.read()
        await f.write(content)

    book.file_path = file_path
    book.file_type = ext
    book.file_size = len(content)
    book.status = "uploaded"
    book.phase1_done = False
    book.phase2_done = False
    book.phase3_done = False
    await db.commit()

    # Encolar en la cola serializada
    book.status = "queued"
    await db.commit()

    from app.workers.queue_manager import enqueue as q_enqueue
    q_enqueue(current_user.id, book_id, book.title, ["1", "2", "3", "4", "5", "6"])

    return {"id": book_id, "status": "queued", "task_id": None}


# ── Descargar archivo original ────────────────────────────────
@router.get("/{book_id}/download")
async def download_book(
    book_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from fastapi.responses import FileResponse
    result = await db.execute(select(Book).where(Book.id == book_id))
    book = result.scalar_one_or_none()
    if not book or not book.file_path or not os.path.exists(book.file_path):
        raise HTTPException(404, "Archivo no encontrado")

    filename = f"{book.title}.{book.file_type}"
    return FileResponse(
        book.file_path,
        media_type="application/octet-stream",
        filename=filename
    )
