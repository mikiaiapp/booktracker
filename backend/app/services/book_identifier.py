"""
Phase 1: Identify book and gather metadata.
1. Extract hints from the file (title, author from metadata)
2. Search Open Library + Google Books for book data
3. Search Wikipedia for author bio
4. Download cover image
5. Get author bibliography with covers via Google Books
"""
import asyncio
import httpx
import re
import os
from urllib.parse import quote
from typing import Optional
import fitz  # PyMuPDF
from app.core.config import settings


async def identify_book(file_path: str, file_type: str, fallback_title: str, covers_dir: Optional[str] = None,
                        book_id: Optional[str] = None, api_keys: dict = None, on_stage=None, on_step=None) -> dict:
    """
    Identifica el libro. `on_step(texto)` (opcional, síncrona) cuenta qué se está haciendo en cada momento. `on_stage(meta, etiqueta)` (async, opcional) se llama cada vez que hay datos
    nuevos útiles (título, carátula, sinopsis…) para que se guarden al momento.
    """
    if on_step: on_step("Leyendo metadatos y carátula del archivo…")
    hints = await extract_file_hints(file_path, file_type)
    title = hints.get("title") or fallback_title
    author = hints.get("author")

    # Carátula del propio archivo: sirve desde el primer momento (y de respaldo si no hay una online)
    file_cover = None
    if hints.get("cover_bytes") and covers_dir and book_id:
        file_cover = _save_cover_bytes(hints["cover_bytes"], covers_dir, book_id)

    base = {"title": title, "author": author}
    if hints.get("description") and len(hints["description"]) > 80:
        base["synopsis"] = hints["description"]
    for k in ("language", "isbn"):
        if hints.get(k):
            base[k] = hints[k]
    if file_cover:
        base["cover_local"] = file_cover
    if on_stage:
        await on_stage(base, "Datos del archivo leídos")

    async def stage(meta: dict, label: str):
        meta = dict(meta)
        meta.pop("_ol_author_key", None)
        if on_stage:
            await on_stage(meta, label)

    metadata = await search_book_metadata(title, author, api_keys=api_keys, on_stage=stage,
                                          covers_dir=covers_dir, book_id=book_id, file_hints=hints, on_step=on_step,
                                          with_bibliography=False, defer_slow=True)  # lo lento (IA) va al final, en segundo plano
    if file_cover and not metadata.get("cover_local"):
        metadata["cover_local"] = file_cover
    return metadata


def _save_cover_bytes(data: bytes, covers_dir: str, book_id: str) -> Optional[str]:
    """Guarda unos bytes de imagen como JPEG en la carpeta de carátulas."""
    import time
    try:
        jpeg = _bytes_to_jpeg(data)
        if len(jpeg) < 1500:
            return None
        os.makedirs(covers_dir, exist_ok=True)
        path = os.path.join(covers_dir, f"{book_id}_cover_{int(time.time())}.jpg")
        with open(path, "wb") as f:
            f.write(jpeg)
        return path
    except Exception as e:
        print(f"Cover save error: {e}")
        return None


async def extract_file_hints(file_path: str, file_type: str) -> dict:
    """Título, autor, descripción, idioma, ISBN y carátula que trae el propio archivo."""
    hints = {}
    try:
        if file_type == "pdf":
            doc = fitz.open(file_path)
            meta = doc.metadata or {}
            hints["title"] = meta.get("title") or ""
            hints["author"] = meta.get("author") or ""
            if not hints["title"] and doc.page_count > 0:
                text = doc[0].get_text()
                lines = [l.strip() for l in text.split("\n") if l.strip()]
                if lines:
                    hints["title"] = lines[0][:100]
            if doc.page_count > 0:
                try:
                    hints["cover_bytes"] = doc[0].get_pixmap(matrix=fitz.Matrix(1.6, 1.6)).tobytes("jpeg")
                except Exception as e:
                    print(f"PDF cover render error: {e}")
            doc.close()
        elif file_type == "epub":
            import ebooklib
            from ebooklib import epub
            book = epub.read_epub(file_path)

            def dc(name):
                vals = book.get_metadata("DC", name)
                return (vals[0][0] or "").strip() if vals else ""

            hints["title"] = dc("title")
            hints["author"] = dc("creator")
            hints["language"] = dc("language")[:10]
            desc = dc("description")
            if desc:
                from bs4 import BeautifulSoup
                hints["description"] = BeautifulSoup(desc, "html.parser").get_text(" ", strip=True)
            ident = dc("identifier").replace("-", "")
            if re.fullmatch(r"\d{13}|\d{9}[\dXx]", ident.replace("urn:isbn:", "")):
                hints["isbn"] = ident.replace("urn:isbn:", "")

            cover = None
            for item in book.get_items_of_type(ebooklib.ITEM_COVER):
                cover = item
                break
            if cover is None:
                for _n, attrs in (book.get_metadata("OPF", "cover") or []):
                    cand = book.get_item_with_id((attrs or {}).get("content", ""))
                    if cand is not None:
                        cover = cand
                        break
            if cover is None:
                for item in book.get_items_of_type(ebooklib.ITEM_IMAGE):
                    if "cover" in (item.get_name() or "").lower() or "portada" in (item.get_name() or "").lower():
                        cover = item
                        break
            if cover is not None:
                hints["cover_bytes"] = cover.get_content()
    except Exception as e:
        print(f"Error extracting hints: {e}")
    return hints


async def search_book_metadata(title: str, author: Optional[str] = None, api_keys: dict = None, on_stage=None,
                               covers_dir: Optional[str] = None, book_id: Optional[str] = None,
                               file_hints: Optional[dict] = None, on_step=None, with_bibliography: bool = True,
                               defer_slow: bool = False) -> dict:
    """`defer_slow`: deja para el final del análisis lo que gasta IA (sinopsis, biografía, bibliografía)."""
    step = on_step or (lambda _m: None)
    query = f"{title} {author or ''}".strip()
    metadata = {"title": title, "author": author}
    file_hints = file_hints or {}

    async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
        step("Buscando el libro en Open Library y Google Books…")
        ol_res, gb_res = await asyncio.gather(search_open_library(client, query), search_google_books(client, query),
                                              return_exceptions=True)
        if isinstance(ol_res, Exception):
            print(f"Open Library error: {ol_res}")
        elif ol_res:
            metadata.update(ol_res)
        if isinstance(gb_res, Exception):
            print(f"Google Books error: {gb_res}")
        elif gb_res:
            for k, v in gb_res.items():
                if not metadata.get(k):
                    metadata[k] = v

        # Mejorar portada con Google Books zoom=2 si solo tenemos Open Library
        if metadata.get("cover_url") and "covers.openlibrary.org" in metadata["cover_url"]:
            # Intentar obtener portada de Google Books con mejor resolución
            step("Buscando una carátula de mejor calidad…")
            try:
                isbn = metadata.get("isbn")
                title_q = metadata.get("title", title)
                author_q = metadata.get("author", author or "")
                gb_cover = await _get_google_books_cover(client, title_q, author_q, isbn)
                if gb_cover:
                    metadata["cover_url"] = gb_cover
            except Exception as e:
                print(f"GB cover upgrade error: {e}")

        # Tiendas online (Amazon.es, TodosTusLibros): carátula buena y sinopsis real del editor,
        # sobre todo en novedades y libros en español que Open Library / Google Books no traen
        file_syn = file_hints.get("description") or ""
        have_syn = max(len(metadata.get("synopsis") or ""), len(file_syn))
        if have_syn < 400 or not metadata.get("cover_url") or "openlibrary.org" in (metadata.get("cover_url") or ""):
            step("Buscando carátula y sinopsis en tiendas online (Amazon, TodosTusLibros)…")
            try:
                from app.services.book_web import search_web_sources
                web = await search_web_sources(metadata.get("title") or title, metadata.get("author") or author)
                if web.get("cover_url"):
                    metadata["cover_url"] = web["cover_url"]
                if web.get("synopsis") and len(web["synopsis"]) > have_syn:
                    metadata["synopsis"] = web["synopsis"]
                if web.get("isbn") and not metadata.get("isbn"):
                    metadata["isbn"] = web["isbn"]
            except Exception as e:
                print(f"Tiendas online: {e}")

        # La descripción del propio archivo vale si es mejor que la de las bibliotecas online
        desc = file_syn
        if len(desc) > len(metadata.get("synopsis") or ""):
            metadata["synopsis"] = desc

        # Carátula online: se descarga ya para que la ficha la tenga cuanto antes
        if metadata.get("cover_url") and covers_dir and book_id:
            step("Descargando la carátula…")
            try:
                local = await download_cover(metadata["cover_url"], covers_dir, book_id)
                if local:
                    metadata["cover_local"] = local
            except Exception as e:
                print(f"Cover error: {e}")

        # Sinopsis con la IA de Ajustes si falta o es muy corta
        if not defer_slow and (not metadata.get("synopsis") or len(metadata.get("synopsis", "")) < 200):
            step("Redactando la sinopsis con la IA…")
            try:
                from app.services.ai_analyzer import _call_ai
                book_title = metadata.get("title") or title
                book_author = metadata.get("author") or author or "autor desconocido"
                year = metadata.get("year", "")
                genre = metadata.get("genre", "")
                system = "Eres un experto literario. Escribe en español con precisión y detalle."
                user = f"""Escribe una sinopsis completa e informativa (mínimo 250 palabras, máximo 400) del libro:
Título: "{book_title}"
Autor: {book_author}
{f"Año: {year}" if year else ""}
{f"Género: {genre}" if genre else ""}

Incluye: argumento principal, contexto histórico o social si es relevante, personajes clave y tono narrativo.
Escribe en tercera persona, sin spoilers del final. No empieces con "En este libro" ni "Este libro".
Si no conoces este libro, responde solo: DESCONOCIDO."""
                synopsis, _model = await _call_ai(system, user, max_tokens=800, api_keys=api_keys)
                if synopsis and len(synopsis) > 150 and "DESCONOCIDO" not in synopsis[:40]:
                    metadata["synopsis"] = synopsis.strip()
                    print(f"AI synopsis generated: {len(synopsis)} chars")
            except Exception as e:
                print(f"AI synopsis error: {e}")

        # Ficha básica guardada ya: título, carátula y sinopsis no esperan a la biografía ni a la bibliografía
        if on_stage:
            await on_stage(metadata, "Ficha del libro guardada")

        author_name = metadata.get("author") or author
        if author_name:
            if not metadata.get("author_bio") and not defer_slow:
                step("Preparando la biografía del autor (Wikipedia + IA)…")
                try:
                    bio_data = await search_wikipedia_author(client, author_name, api_keys=api_keys)
                    if bio_data:
                        metadata.update(bio_data)
                        if on_stage:
                            await on_stage(bio_data, "Biografía del autor guardada")
                except Exception as e:
                    print(f"Wikipedia error: {e}")

            author_name = metadata.get("author") or author
            if author_name and with_bibliography:
                step("Reuniendo la bibliografía del autor (Google Books y Open Library)…")
                try:
                    biblio = await get_author_bibliography(author_name, api_keys=api_keys, on_step=step)
                    if biblio:
                        metadata["author_bibliography"] = biblio
                except Exception as e:
                    print(f"Bibliography error: {e}")

        metadata.pop("_ol_author_key", None)

    return metadata


async def _get_google_books_cover(client, title, author, isbn=None):
    """Obtener portada de Google Books en buena resolución, priorizando edición española."""
    try:
        queries = []
        if isbn:
            queries.append(f"https://www.googleapis.com/books/v1/volumes?q=isbn:{isbn}&maxResults=5&langRestrict=es&country=ES")
            queries.append(f"https://www.googleapis.com/books/v1/volumes?q=isbn:{isbn}&maxResults=5")
        else:
            q = quote(f"{title} {author}".strip())
            queries.append(f"https://www.googleapis.com/books/v1/volumes?q={q}&maxResults=5&langRestrict=es&country=ES")
            queries.append(f"https://www.googleapis.com/books/v1/volumes?q={q}&maxResults=5")

        for url in queries:
            r = await client.get(url)
            items = r.json().get("items", [])
            if not items:
                continue
            # Preferir resultado con idioma español
            def score(item):
                info = item.get("volumeInfo", {})
                return (info.get("language") == "es") * 2 + bool(info.get("imageLinks"))
            best = max(items, key=score)
            links = best.get("volumeInfo", {}).get("imageLinks", {})
            for key in ("extraLarge", "large", "medium", "small", "thumbnail", "smallThumbnail"):
                if links.get(key):
                    cover = links[key].replace("http://", "https://")
                    # zoom=1 siempre disponible; zoom>1 suele dar 404
                    cover = cover.replace("zoom=2", "zoom=1").replace("zoom=3", "zoom=1")
                    return cover
    except Exception:
        pass
    return None


async def search_open_library(client: httpx.AsyncClient, query: str) -> dict:
    url = f"https://openlibrary.org/search.json?q={quote(query)}&limit=1"
    r = await client.get(url)
    data = r.json()
    if not data.get("docs"):
        return {}
    doc = data["docs"][0]
    result = {}
    result["title"] = doc.get("title", "")
    if doc.get("author_name"):
        result["author"] = doc["author_name"][0]
    if doc.get("isbn"):
        result["isbn"] = doc["isbn"][0]
    if doc.get("first_publish_year"):
        result["year"] = doc["first_publish_year"]
    if doc.get("number_of_pages_median"):
        result["pages"] = doc["number_of_pages_median"]
    if doc.get("language"):
        result["language"] = doc["language"][0] if doc["language"] else None
    if doc.get("cover_i"):
        result["cover_url"] = f"https://covers.openlibrary.org/b/id/{doc['cover_i']}-L.jpg"
    if doc.get("description"):
        desc = doc["description"]
        result["synopsis"] = desc.get("value", desc) if isinstance(desc, dict) else str(desc)
    elif doc.get("first_sentence"):
        result["synopsis"] = doc["first_sentence"].get("value", "")
    if doc.get("author_key"):
        result["_ol_author_key"] = doc["author_key"][0]
    return result


async def search_google_books(client: httpx.AsyncClient, query: str) -> dict:
    # Intentar primero restringido a español, luego sin restricción
    for lang_restrict in ("es", ""):
        url = f"https://www.googleapis.com/books/v1/volumes?q={quote(query)}&maxResults=5"
        if lang_restrict:
            url += f"&langRestrict={lang_restrict}"
        try:
            r = await client.get(url)
            data = r.json()
        except Exception:
            continue
        items = data.get("items", [])
        if not items:
            continue

        # Escoger el mejor resultado: preferir idioma español
        def score(item):
            info = item.get("volumeInfo", {})
            lang = info.get("language", "")
            has_cover = bool(info.get("imageLinks"))
            has_isbn = any(i.get("type") in ("ISBN_13","ISBN_10") for i in info.get("industryIdentifiers",[]))
            return (lang == "es") * 4 + has_cover * 2 + has_isbn * 1

        best = max(items, key=score)
        info = best.get("volumeInfo", {})

        result = {}
        result["title"] = info.get("title", "")
        if info.get("authors"):
            result["author"] = info["authors"][0]
        ids = info.get("industryIdentifiers", [])
        for ident in ids:
            if ident.get("type") in ("ISBN_13", "ISBN_10"):
                result["isbn"] = ident.get("identifier")
                break
        if info.get("publishedDate"):
            try:
                y = info["publishedDate"][:4]
                if y.isdigit():
                    result["year"] = int(y)
            except:
                pass
        if info.get("pageCount"):
            result["pages"] = info["pageCount"]
        if info.get("categories"):
            result["genre"] = info["categories"][0]
        if info.get("language"):
            result["language"] = info["language"]
        if info.get("description"):
            result["synopsis"] = info["description"]
        if info.get("imageLinks"):
            links = info["imageLinks"]
            for key in ("large", "medium", "small", "thumbnail", "smallThumbnail"):
                if links.get(key):
                    cover = links[key].replace("http://", "https://")
                    cover = cover.replace("zoom=2", "zoom=1").replace("zoom=3", "zoom=1")
                    result["cover_url"] = cover
                    break
        return result
    return {}


async def _fetch_wikipedia_extract(client: httpx.AsyncClient, lang: str, author_name: str) -> str:
    """Obtiene el extracto completo de intro de Wikipedia para un autor."""
    try:
        search_url = (
            f"https://{lang}.wikipedia.org/w/api.php"
            f"?action=query&list=search&srsearch={quote(author_name)}&format=json&srlimit=3"
        )
        r = await client.get(search_url)
        results = r.json().get("query", {}).get("search", [])
        if not results:
            return ""

        # Intentar los primeros 3 resultados — el primero puede no ser el autor
        name_parts = {p.lower() for p in author_name.split() if len(p) > 2}
        for hit in results:
            page_title = hit["title"]
            content_url = (
                f"https://{lang}.wikipedia.org/w/api.php"
                f"?action=query&titles={quote(page_title)}&prop=extracts"
                f"&exintro=false&explaintext=true&format=json"
            )
            r2 = await client.get(content_url)
            pages = r2.json().get("query", {}).get("pages", {})
            extract = next(iter(pages.values()), {}).get("extract", "").strip()
            if extract and any(p in extract.lower() for p in name_parts):
                return re.sub(r"\s+", " ", extract).strip()
        return ""
    except Exception as e:
        print(f"Wikipedia {lang} error for '{author_name}': {e}")
        return ""


async def get_author_bio_rich(author_name: str, api_keys: dict = None) -> str:
    """
    Genera una biografía completa y rica en español para un autor.
    Estrategia:
    1. Recopila texto crudo de Wikipedia ES y/o EN (sin límite de longitud )
    2. Pide a la IA que redacte una biografía extensa, fluida y en español,
       usando ese texto como fuente — nunca menor de 400 palabras.
    3. Si Wikipedia no tiene nada, la IA la genera desde su conocimiento.
    Devuelve string vacío si falla todo.
    """
    from app.services.ai_analyzer import _call_ai

    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
        # Recopilar fuentes — ES primero, EN como complemento
        es_extract = await _fetch_wikipedia_extract(client, "es", author_name)
        en_extract = await _fetch_wikipedia_extract(client, "en", author_name)

    # Construir contexto para la IA (hasta ~6000 chars entre las dos fuentes)
    sources = []
    if es_extract:
        sources.append(f"[Wikipedia ES]\n{es_extract[:3000]}")
    if en_extract:
        sources.append(f"[Wikipedia EN]\n{en_extract[:3000]}")
    source_text = "\n\n".join(sources)

    if source_text:
        system = (
            "Eres un biógrafo literario experto. Redactas biografías de autores en español "
            "de forma fluida, rica y bien estructurada, dirigidas a lectores interesados en literatura."
        )
        user = (
            f"Redacta una biografía completa en español de {author_name} usando como fuente "
            f"los siguientes textos de Wikipedia. La biografía debe:\n"
            f"- Estar íntegramente en español, con prosa natural y elegante\n"
            f"- Tener entre 400 y 600 palabras\n"
            f"- Cubrir: datos biográficos esenciales, formación y trayectoria, "
            f"obras más importantes, estilo literario, premios y reconocimientos, "
            f"curiosidades o datos relevantes\n"
            f"- No incluir secciones ni títulos — solo texto corrido\n"
            f"- No mencionar que proviene de Wikipedia\n\n"
            f"Fuentes:\n{source_text}"
        )
    else:
        # Sin fuentes — la IA genera desde su conocimiento
        print(f"Bio: sin fuentes Wikipedia para '{author_name}', generando desde conocimiento IA")
        system = (
            "Eres un biógrafo literario experto. Redactas biografías de autores en español "
            "de forma fluida, rica y bien estructurada."
        )
        user = (
            f"Redacta una biografía completa en español de {author_name}. La biografía debe:\n"
            f"- Estar íntegramente en español, con prosa natural y elegante\n"
            f"- Tener entre 400 y 600 palabras\n"
            f"- Cubrir: datos biográficos esenciales, formación y trayectoria, "
            f"obras más importantes, estilo literario, premios y reconocimientos, "
            f"curiosidades o datos relevantes\n"
            f"- No incluir secciones ni títulos — solo texto corrido\n"
            f"Si no conoces al autor, indica brevemente que no hay información disponible."
        )

    try:
        bio, _model = await _call_ai(system, user, max_tokens=3000, api_keys=api_keys)
        if bio and len(bio) > 100:
            print(f"Bio generada para '{author_name}': {len(bio)} chars")
            return bio.strip()
    except Exception as e:
        print(f"Error generando bio para '{author_name}': {e}")

    return ""


# Alias para compatibilidad con llamadas existentes
async def get_author_bio_in_spanish(author_name: str, api_keys: dict = None) -> str:
    return await get_author_bio_rich(author_name, api_keys=api_keys)


async def search_wikipedia_author(client: httpx.AsyncClient, author_name: str, api_keys: dict = None) -> dict:
    """Wrapper para fase 1: obtiene bio rica en español."""
    bio = await get_author_bio_rich(author_name, api_keys=api_keys)
    return {"author_bio": bio} if bio else {}


def _normalize_title(title: str) -> str:
    """Extrae el título principal descartando subtítulos de edición."""
    t = re.sub(r'\s*\([^)]*\)', '', title)
    t = t.split(' / ')[0]
    t = re.sub(r'\s*:\s*(Inspectora|Pack|Estuche|Trilog|Tetral|Serie|Saga|Colec).*', '', t, flags=re.IGNORECASE)
    return re.sub(r'\s+', ' ', t).strip().lower()


def _is_pack_or_collection(title: str) -> bool:
    """Detecta packs, estuches y colecciones que no son libros individuales."""
    patterns = [
        r'\bpack\b', r'\bestuche\b', r'\btrilog[íi]a\b', r'\btetralog[íi]a\b',
        r'\bsaga\b', r'\bcoleccion\b', r'\bcolecci[oó]n\b', r'\bserie\b',
        r'\bomnibus\b', r'\bcomplet[ao]\b', r'\b\d+ libros\b',
        r'Premio Planeta \d{4}',
        r'\w+\s+\d{4}\s*\(',
        r'Estuche\s+con',
    ]
    return any(re.search(p, title, re.IGNORECASE) for p in patterns)


async def get_author_bibliography(author_name: str, api_keys: dict = None, on_step=None, known: list = None, library: list = None) -> list:
    """
    Obtiene bibliografía completa del autor combinando:
      - Google Books (paginado hasta 200 resultados, ES + sin filtro)
      - Open Library (obras del autor, cobertura superior para autores españoles)
    Deduplica por ISBN y por título normalizado, prioriza ediciones en español,
    y normaliza títulos al castellano via IA para los que no lo están.
    """
    import asyncio as _asyncio

    # ── Helpers internos ──────────────────────────────────────────────────────

    async def _fetch_gb_page(session: httpx.AsyncClient, lang: str, start_index: int) -> list:
        """Una página de Google Books (max 40 por llamada)."""
        url = (
            f"https://www.googleapis.com/books/v1/volumes"
            f"?q=inauthor:{quote(author_name)}&maxResults=40&startIndex={start_index}"
        )
        if lang:
            url += f"&langRestrict={lang}"
        try:
            r = await session.get(url)
            if r.status_code != 200:
                return []
            data = r.json()
            return data.get("items", [])
        except Exception as e:
            print(f"GB fetch error (lang={lang!r}, start={start_index}): {e}")
            return []

    async def _fetch_gb_all(lang: str) -> list:
        """Pagina Google Books hasta agotar resultados (máx ~200)."""
        async with httpx.AsyncClient(timeout=20, follow_redirects=True) as session:
            items = []
            for start in range(0, 201, 40):
                page = await _fetch_gb_page(session, lang, start)
                if not page:
                    break
                items.extend(page)
                if len(page) < 40:
                    break  # última página
                await _asyncio.sleep(0.3)  # respetar rate limit
        return items

    async def _fetch_ol() -> list:
        """
        Open Library: busca el autor y recorre sus obras.
        Devuelve lista de dicts con {title, isbn, year, cover_url, lang}.
        """
        results = []
        try:
            async with httpx.AsyncClient(timeout=25, follow_redirects=True) as session:
                # 1. Encontrar el author_key de OL
                r = await session.get(
                    f"https://openlibrary.org/search/authors.json?q={quote(author_name)}&limit=3"
                )
                docs = r.json().get("docs", [])
                if not docs:
                    return []

                # Elegir el que más coincide con el nombre
                name_parts = {w.lower() for w in author_name.split() if len(w) > 2}
                best = None
                for doc in docs:
                    n = doc.get("name", "")
                    parts = {w.lower() for w in n.split() if len(w) > 2}
                    if len(name_parts & parts) >= min(2, len(name_parts)):
                        best = doc
                        break
                if not best:
                    best = docs[0]

                author_key = best.get("key", "")
                if not author_key:
                    return []

                # 2. Obtener obras del autor (paginado en bloques de 50)
                all_works = []
                for offset in range(0, 501, 50):
                    r2 = await session.get(
                        f"https://openlibrary.org/authors/{author_key}/works.json"
                        f"?limit=50&offset={offset}"
                    )
                    if r2.status_code != 200:
                        break
                    data = r2.json()
                    entries = data.get("entries", [])
                    if not entries:
                        break
                    all_works.extend(entries)
                    if len(entries) < 50:
                        break
                    await _asyncio.sleep(0.3)

                print(f"OL: {len(all_works)} obras para '{author_name}'")

                # 3. Para cada obra, extraer título, año y cover
                for work in all_works:
                    title = work.get("title", "").strip()
                    if not title or _is_pack_or_collection(title):
                        continue

                    year = None
                    if work.get("first_publish_date"):
                        try:
                            y = str(work["first_publish_date"])[:4]
                            if y.isdigit():
                                year = int(y)
                        except:
                            pass

                    cover_url = None
                    covers = work.get("covers", [])
                    if covers and covers[0] > 0:
                        cover_url = f"https://covers.openlibrary.org/b/id/{covers[0]}-L.jpg"

                    # ISBN: buscar en la primera edición disponible
                    isbn = None
                    work_key = work.get("key", "")
                    if work_key:
                        try:
                            r3 = await session.get(
                                f"https://openlibrary.org{work_key}/editions.json?limit=10"
                            )
                            if r3.status_code == 200:
                                editions = r3.json().get("entries", [])
                                # Preferir edición española
                                es_editions = [e for e in editions if e.get("languages") and
                                               any("spa" in str(l) for l in e.get("languages", []))]
                                target_editions = es_editions or editions
                                for ed in target_editions:
                                    ids = ed.get("isbn_13") or ed.get("isbn_10") or []
                                    if ids:
                                        isbn = ids[0]
                                        break
                                    # cover desde edición si no tenemos
                                    if not cover_url:
                                        ec = ed.get("covers", [])
                                        if ec and ec[0] > 0:
                                            cover_url = f"https://covers.openlibrary.org/b/id/{ec[0]}-L.jpg"
                        except Exception:
                            pass

                    results.append({
                        "title": title,
                        "isbn": isbn,
                        "year": year,
                        "cover_url": cover_url,
                        "synopsis": "",
                        "lang": "es" if any(
                            w in title.lower() for w in ["el ", "la ", "los ", "las ", "un ", "una "]
                        ) else "",
                    })
        except Exception as e:
            print(f"OL bibliography error for '{author_name}': {e}")
        return results

    def _extract_gb_entry(item: dict) -> dict | None:
        info = item.get("volumeInfo", {})
        title = info.get("title", "").strip()
        authors = info.get("authors", [])
        if not title or not authors:
            return None
        if author_name.lower() not in " ".join(authors).lower():
            return None
        if len(authors) > 2 or author_name.lower() not in authors[0].lower():
            return None        # antología, o edición con prólogo/edición de otra persona: no es una obra suya
        if _is_pack_or_collection(title):
            return None

        isbn = None
        for ident in info.get("industryIdentifiers", []):
            if ident.get("type") in ("ISBN_13", "ISBN_10"):
                isbn = ident.get("identifier")
                break

        year = None
        if info.get("publishedDate"):
            try:
                y = info["publishedDate"][:4]
                if y.isdigit():
                    year = int(y)
            except:
                pass

        cover_url = None
        if info.get("imageLinks"):
            links = info["imageLinks"]
            for key in ("large", "medium", "small", "thumbnail", "smallThumbnail"):
                if links.get(key):
                    cover_url = links[key].replace("http://", "https://")
                    cover_url = cover_url.replace("zoom=2", "zoom=1").replace("zoom=3", "zoom=1")
                    break
        if not cover_url and isbn:
            cover_url = f"https://covers.openlibrary.org/b/isbn/{isbn}-M.jpg"

        synopsis = info.get("description", "")[:400] if info.get("description") else ""
        lang = info.get("language", "")

        return {"title": title, "isbn": isbn, "year": year,
                "cover_url": cover_url, "synopsis": synopsis, "lang": lang}

    async def _spanish_title_for(title: str, author: str):
        from app.services.ai_analyzer import _call_ai
        # Prompt más agresivo para normalizar a la versión canónica en español
        result, _model = await _call_ai(
            "Eres un experto en literatura y edición española. "
            "Responde ÚNICAMENTE con el título oficial en castellano (edición España), sin explicaciones ni puntuación adicional.",
            f"¿Cuál es el título canónico en castellano del libro '{title}' de {author}? "
            "Si es una traducción, devuelve el título de la edición española más conocida. "
            "Si no tiene traducción, devuelve el original.",
            max_tokens=60,
            api_keys=api_keys
        )
        if result:
            clean = result.strip().strip('"').strip("'")
            if len(clean) > 1:
                return clean
        return title

    async def _ensure_synopsis(entry, author):
        """Si falta sinopsis, genera una breve con IA."""
        if entry.get("synopsis") and len(entry["synopsis"]) > 80:
            return entry
        from app.services.ai_analyzer import _call_ai
        res, _model = await _call_ai(
            "Eres un bibliotecario experto. Escribe en español.",
            f"Escribe una sinopsis muy breve (2 frases, max 50 palabras) del libro '{entry['title']}' de {author}.",
            max_tokens=150,
            api_keys=api_keys
        )
        if res:
            entry["synopsis"] = res.strip()
        return entry

    # ── Recopilación en paralelo ──────────────────────────────────────────────
    gb_es_items, gb_all_items, ol_entries = await _asyncio.gather(
        _fetch_gb_all("es"),
        _fetch_gb_all(""),
        _fetch_ol(),
    )

    # ── Deduplicación: una entrada por obra (ediciones, reediciones; las traducciones, con IA más abajo) ──
    from app.services.biblio_dedupe import dedupe, cluster_with_ai, title_key, isbns_of

    def _rank(e):  # en igual obra, manda la edición en español, luego la que tiene ISBN y portada
        return (e.get("lang") == "es", bool(e.get("isbn")), bool(e.get("cover_url")))

    crudo = []
    for item in gb_es_items + gb_all_items:
        entry = _extract_gb_entry(item)
        if entry:
            crudo.append(entry)
    crudo.extend(ol_entries)
    crudo.sort(key=_rank, reverse=True)
    seen_norm = {title_key(e["title"]): e for e in dedupe(crudo, author_name)}

    print(f"Bibliografía '{author_name}': {len(seen_norm)} títulos únicos "
          f"(GB_es={len(gb_es_items)}, GB_all={len(gb_all_items)}, OL={len(ol_entries)})")

    # ── Normalizar títulos al castellano y asegurar sinopsis via IA ──────────
    entries = list(seen_norm.values())

    # Bibliografía ya guardada (de este autor en otro libro): lo conocido se conserva tal cual, sin
    # volver a traducir títulos con la IA; solo se procesan los títulos nuevos
    known = known or []
    known_keys = set()
    for k in known:
        known_keys |= {"i:" + i for i in isbns_of(k)}
        for t in [k.get("title", "")] + list(k.get("aliases") or []):
            known_keys.add("t:" + title_key(t))
    if known:
        nuevos = [e for e in entries
                  if not ({"i:" + i for i in isbns_of(e)} & known_keys)
                  and "t:" + title_key(e["title"]) not in known_keys]
        print(f"Bibliografía '{author_name}': {len(known)} ya conocidos, {len(nuevos)} nuevos")
        entries = nuevos

    # OPTIMIZACIÓN CRÍTICA: No usamos IA para cada libro de la bibliografía
    # Esto agotaba la cuota de Gemini/Groq al procesar autores con muchos libros.
    # Solo normalizamos el título si es estrictamente necesario y no tiene sinopsis.
    
    semaphore = _asyncio.Semaphore(3) # Reducir concurrencia para evitar 429
    ia_disponible = True  # al primer fallo de IA (p. ej. cuota) se deja de intentar en el resto

    hechos = 0

    async def _process_entry(entry):
        nonlocal ia_disponible, hechos
        async with semaphore:
            hechos += 1
            if on_step:
                on_step(f"Bibliografía del autor: título {hechos} de {min(len(entries), 15)}…")
            # Solo intentamos normalizar si no parece español y es un título corto
            # para no gastar tokens en libros que ya están bien.
            if False and ia_disponible and entry.get("lang") != "es" and len(entry["title"]) < 100:   # desactivado: las traducciones se unen después con biblio_dedupe
                try:
                    entry["title"] = await _spanish_title_for(entry["title"], author_name)
                except Exception as e:
                    ia_disponible = False
                    print(f"Bibliografía: sin IA para normalizar títulos ({e})")
            
            # NO llamar a _ensure_synopsis para cada libro de la bibliografía.
            # Es demasiado costoso. Dejamos la sinopsis vacía si no vino de GB/OL.
            return entry

    # Solo procesamos los primeros 40 libros para no saturar la API en una sola ráfaga
    # El resto se devuelven tal cual.
    to_process = entries[:15]
    others = entries[15:]

    processed = await _asyncio.gather(*[_process_entry(e) for e in to_process],
                                       return_exceptions=True)
    
    result = [e for e in processed if isinstance(e, dict)]
    result.extend(others)

    result.extend(dict(k) for k in known)

    # Unir traducciones y ediciones que se colaron (también en lo ya guardado de otros análisis)
    result = dedupe(result, author_name)
    try:
        from app.services.ai_analyzer import _call_ai as _ai
        from app.services.biblio_dedupe import reconcile
        result = await reconcile(result, library or [], author_name, _ai, api_keys=api_keys, on_step=on_step)
    except Exception as e:
        print(f"Bibliografía: no se pudieron unir traducciones ({e})")

    # Limpiar campo interno y ordenar por año desc (más moderno primero)
    for e in result:
        e.pop("lang", None)
    
    # Ordenar: nulos al final, el resto DESC
    result.sort(key=lambda x: (x.get("year") is None, -(x.get("year") or 0)))
    return result


def _bytes_to_jpeg(data: bytes) -> bytes:
    """Convierte cualquier formato de imagen soportado por Pillow a JPEG RGB.
    Soporta: JPEG, PNG, WebP, AVIF, BMP, TIFF, GIF, ICO, TGA, PPM, HEIC* y más.
    (*HEIC requiere pillow-heif instalado aparte)
    Devuelve los bytes JPEG resultantes, o los bytes originales si falla la conversión."""
    try:
        from PIL import Image
        import io
        img = Image.open(io.BytesIO(data))
        # Aplanar transparencia sobre fondo blanco (PNG, WebP con alpha, etc.)
        if img.mode in ("RGBA", "LA", "P"):
            background = Image.new("RGB", img.size, (255, 255, 255))
            if img.mode == "P":
                img = img.convert("RGBA")
            background.paste(img, mask=img.split()[-1] if img.mode in ("RGBA", "LA") else None)
            img = background
        elif img.mode != "RGB":
            img = img.convert("RGB")
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=92, optimize=True)
        return out.getvalue()
    except Exception as e:
        print(f"Image conversion error: {e}")
        return data  # fallback: devolver original sin convertir


async def download_cover(cover_url: str, covers_dir: str, book_id: str) -> Optional[str]:
    """Descarga una imagen de cualquier formato y la guarda como JPEG.
    Intenta con distintos User-Agent y sin Referer para maximizar compatibilidad."""
    import time
    os.makedirs(covers_dir, exist_ok=True)
    filename = f"{book_id}_cover_{int(time.time())}.jpg"
    local_path = os.path.join(covers_dir, filename)

    # Distintas configuraciones de headers para sortear restricciones de servidor
    header_variants = [
        {   # Navegador estándar
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        },
        {   # Bot neutro
            "User-Agent": "BookTracker/2.0 (+https://booktracker.app)",
            "Accept": "image/*,*/*;q=0.8",
        },
        {   # Sin headers especiales
        },
    ]

    for headers in header_variants:
        try:
            async with httpx.AsyncClient(timeout=30, follow_redirects=True, headers=headers) as client:
                r = await client.get(cover_url)
            if r.status_code == 200 and len(r.content) > 500:
                jpeg_data = _bytes_to_jpeg(r.content)
                if len(jpeg_data) > 500:
                    with open(local_path, "wb") as f:
                        f.write(jpeg_data)
                    print(f"Cover descargada: {cover_url[:60]}… → {local_path}")
                    return local_path
            elif r.status_code in (403, 401, 429):
                print(f"Cover HTTP {r.status_code} con headers={list(headers.keys())}, reintentando…")
                continue
        except Exception as e:
            print(f"Cover download error ({cover_url[:60]}…): {e}")
            continue

    print(f"Cover no descargable tras {len(header_variants)} intentos: {cover_url[:80]}")
    return None


async def find_publication_year(title: str, author: Optional[str] = None, isbn: Optional[str] = None) -> Optional[int]:
    """
    Año de primera publicación de un libro: Open Library (first_publish_year) y, si no, Google Books (fecha más antigua
    entre las ediciones que coinciden en título y autor, o la de su ISBN). None si no se encuentra con seguridad.
    """
    from app.services.biblio_dedupe import title_key
    import datetime as _dt
    limite = _dt.date.today().year + 1
    wanted = title_key(title or "")
    last = ""
    if author:
        partes = [w for w in re.sub(r"[^a-záéíóúñü ]", " ", author.lower()).split() if len(w) > 2]
        last = partes[-1] if partes else ""

    def ok_year(y):
        return isinstance(y, int) and 1400 <= y <= limite

    def same(t: str) -> bool:
        k = title_key(t or "")
        return bool(k) and (k == wanted or (len(wanted) > 6 and (wanted in k or k in wanted)))

    async with httpx.AsyncClient(timeout=20, follow_redirects=True) as c:
        # Open Library
        try:
            q = f"https://openlibrary.org/search.json?title={quote(title)}&limit=8&fields=title,author_name,first_publish_year"
            if author:
                q += f"&author={quote(author)}"
            r = await c.get(q)
            if r.status_code == 200:
                ys = []
                for d in r.json().get("docs", []):
                    if not same(d.get("title", "")):
                        continue
                    if last and not any(last in (a or "").lower() for a in d.get("author_name", [])):
                        continue
                    if ok_year(d.get("first_publish_year")):
                        ys.append(d["first_publish_year"])
                if ys:
                    return min(ys)
        except Exception as e:
            print(f"[AÑO] Open Library «{title}»: {e}")
        # Google Books
        try:
            qs = [f"isbn:{isbn}"] if isbn else []
            qs.append(f"intitle:{title}" + (f"+inauthor:{author}" if author else ""))
            ys = []
            for qq in qs:
                r = await c.get("https://www.googleapis.com/books/v1/volumes", params={"q": qq, "maxResults": 20})
                if r.status_code != 200:
                    continue
                for it in r.json().get("items", []):
                    info = it.get("volumeInfo", {})
                    if not same(info.get("title", "")):
                        continue
                    if last and not any(last in (a or "").lower() for a in info.get("authors", [])):
                        continue
                    y = str(info.get("publishedDate", ""))[:4]
                    if y.isdigit() and ok_year(int(y)):
                        ys.append(int(y))
                if ys:
                    return min(ys)
        except Exception as e:
            print(f"[AÑO] Google Books «{title}»: {e}")
    return None


def search_title(title: str) -> str:
    """Título limpio para buscar: sin punto final y sin la repetición bilingüe («Elena Blanco. El origen Elena Blanco. The beginning»)."""
    t = re.sub(r"\s+", " ", (title or "")).strip().strip(".").strip()
    words = t.split(" ")
    if len(words) >= 6:
        first = " ".join(words[:2]).lower()
        for i in range(3, len(words) - 1):
            if " ".join(words[i:i + 2]).lower() == first:
                t = " ".join(words[:i]).strip().rstrip(".")
                break
    return t


async def enrich_work(title: str, author: Optional[str] = None, isbn: Optional[str] = None) -> dict:
    """
    Carátula, sinopsis y año de publicación de una obra (para bibliografías y fichas sin datos). Fuentes abiertas y
    tolerantes: Open Library, Apple Books (iTunes Search, ebooks en español) y Google Books (con espera si limita).
    Devuelve {cover_url?, synopsis?, year?, isbn?}; solo lo que encuentra con título y autor coincidentes.
    """
    from app.services.biblio_dedupe import title_key
    import datetime as _dt
    title = search_title(title)
    limite = _dt.date.today().year + 1
    wanted = title_key(title)
    last = ""
    if author:
        partes = [w for w in re.sub(r"[^a-záéíóúñü ]", " ", author.lower()).split() if len(w) > 2]
        last = partes[-1] if partes else ""

    def same(t: str) -> bool:
        k = title_key(t or "")
        return bool(k) and (k == wanted or (len(wanted) > 6 and (wanted in k or k in wanted)))

    def author_ok(names) -> bool:
        return not last or any(last in (n or "").lower() for n in (names or []))

    years, covers, synopses, isbns = [], [], [], []

    def add_year(y):
        try:
            y = int(str(y)[:4])
        except Exception:
            return
        if 1400 <= y <= limite:
            years.append(y)

    def plain(html_text: str) -> str:
        t = re.sub(r"<[^>]+>", " ", html_text or "")
        return re.sub(r"\s+", " ", t).strip()

    async with httpx.AsyncClient(timeout=20, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"}) as c:
        # Open Library
        try:
            q = f"https://openlibrary.org/search.json?title={quote(title)}&limit=8&fields=title,author_name,first_publish_year,cover_i,isbn"
            if author:
                q += f"&author={quote(author)}"
            r = await c.get(q)
            if r.status_code == 200:
                for d in r.json().get("docs", []):
                    if same(d.get("title", "")) and author_ok(d.get("author_name")):
                        add_year(d.get("first_publish_year"))
                        if d.get("cover_i"):
                            covers.append(f"https://covers.openlibrary.org/b/id/{d['cover_i']}-L.jpg")
                        if d.get("isbn"):
                            isbns.append(d["isbn"][0])
        except Exception as e:
            print(f"[ENRIQUECER] Open Library «{title}»: {e}")
        # Apple Books (ebooks en español)
        try:
            r = await c.get("https://itunes.apple.com/search", params={"term": f"{title} {author or ''}".strip(), "media": "ebook", "country": "es", "limit": 10})
            if r.status_code == 200:
                ity = []
                for d in r.json().get("results", []):
                    if same(d.get("trackName", "")) and author_ok([d.get("artistName", "")]):
                        if d.get("releaseDate"):
                            try:
                                ity.append(int(d["releaseDate"][:4]))
                            except Exception:
                                pass
                        if d.get("artworkUrl100"):
                            covers.append(re.sub(r"/\d+x\d+(bb)?\.", "/600x600bb.", d["artworkUrl100"]))
                        desc = plain(d.get("description", ""))
                        if len(desc) >= 80:
                            synopses.append(desc[:900])
                if ity and not years:      # la fecha de la edición digital es un último recurso para el año
                    add_year(min(ity))
        except Exception as e:
            print(f"[ENRIQUECER] Apple Books «{title}»: {e}")
        # Google Books: solo si aún falta algo; con una espera si limita
        if not (years and covers and synopses):
            try:
                qs = [f"isbn:{isbn}"] if isbn else []
                qs.append(f"intitle:{title}" + (f"+inauthor:{author}" if author else ""))
                for qq in qs:
                    r = await c.get("https://www.googleapis.com/books/v1/volumes", params={"q": qq, "maxResults": 15})
                    if r.status_code == 429:
                        await asyncio.sleep(6)
                        r = await c.get("https://www.googleapis.com/books/v1/volumes", params={"q": qq, "maxResults": 15})
                    if r.status_code != 200:
                        continue
                    for it in r.json().get("items", []):
                        info = it.get("volumeInfo", {})
                        if not same(info.get("title", "")) or not author_ok(info.get("authors")):
                            continue
                        add_year(info.get("publishedDate", ""))
                        links = info.get("imageLinks") or {}
                        for key in ("large", "medium", "small", "thumbnail"):
                            if links.get(key):
                                covers.append(links[key].replace("http://", "https://").replace("zoom=2", "zoom=1"))
                                break
                        if len(info.get("description", "")) >= 80:
                            synopses.append(plain(info["description"])[:900])
                    if years or covers or synopses:
                        break
            except Exception as e:
                print(f"[ENRIQUECER] Google Books «{title}»: {e}")

    # Sin carátula pero con ISBN: Open Library y Apple Books por ISBN
    if not covers and (isbns or isbn):
        code = re.sub(r"[^0-9Xx]", "", (isbn or isbns[0]))
        try:
            async with httpx.AsyncClient(timeout=15, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"}) as c2:
                u = f"https://covers.openlibrary.org/b/isbn/{code}-L.jpg?default=false"
                r = await c2.get(u)
                if r.status_code == 200 and len(r.content) > 2000:
                    covers.append(u)
                else:
                    r = await c2.get("https://itunes.apple.com/lookup", params={"isbn": code, "country": "es"})
                    for d in (r.json().get("results", []) if r.status_code == 200 else []):
                        if d.get("artworkUrl100"):
                            covers.append(re.sub(r"/\d+x\d+(bb)?\.", "/600x600bb.", d["artworkUrl100"]))
                            if len(plain(d.get("description", ""))) >= 80 and not synopses:
                                synopses.append(plain(d["description"])[:900])
                            break
        except Exception as e:
            print(f"[ENRIQUECER] Carátula por ISBN «{title}»: {e}")

    out = {}
    if years:
        out["year"] = min(years)
    if covers:
        out["cover_url"] = covers[0]
    if synopses:
        out["synopsis"] = max(synopses, key=len)
    if isbns:
        out["isbn"] = isbns[0]
    return out


async def edition_info(isbn: str) -> dict:
    """Datos reales de una edición por ISBN (Open Library): título, idioma (código de 3 letras) y año. {} si no consta."""
    code = re.sub(r"[^0-9Xx]", "", isbn or "")
    if not code:
        return {}
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"}) as c:
            r = await c.get(f"https://openlibrary.org/isbn/{code}.json")
            if r.status_code != 200:
                return {}
            d = r.json()
    except Exception as e:
        print(f"[EDICIÓN] {code}: {e}")
        return {}
    langs = [str(l.get("key", "")).rsplit("/", 1)[-1] for l in d.get("languages", []) if isinstance(l, dict)]
    y = re.search(r"(1[4-9]\d\d|20\d\d)", str(d.get("publish_date", "")))
    out = {}
    if d.get("title"):
        out["title"] = str(d["title"]).strip()
    if langs:
        out["lang"] = langs[0]
    if y:
        out["year"] = int(y.group(1))
    return out


async def find_author_info(author_name: str) -> dict:
    """Foto y años de vida del autor desde su página de Wikipedia (es y, si no, en). {} si no hay una página fiable."""
    if not author_name or not author_name.strip():
        return {}
    claves = re.compile(r"escritor|escritora|novelista|autor|autora|poeta|periodista|ensayista|dramaturg|guionista|conferenciante|"
                        r"writer|novelist|author|poet|journalist|essayist|playwright|speaker|screenwriter|businessman|entrepreneur|economist|"
                        r"economista|empresari|deportista|athlete|compositor|músico|musician", re.I)
    async with httpx.AsyncClient(timeout=15, follow_redirects=True, headers={"User-Agent": "BookTracker/2 (biblioteca personal)"}) as c:
        apellido = re.sub(r"[^a-záéíóúñü]", "", (author_name.split()[-1] if author_name.split() else "").lower())
        titulos = [("es", author_name.strip()), ("en", author_name.strip())]
        # Si el título exacto no existe (variantes del nombre), se busca en Wikipedia y se prueba el primer resultado que lleve el apellido
        for lang in ("es", "en"):
            try:
                rs = await c.get(f"https://{lang}.wikipedia.org/w/api.php", params={
                    "action": "query", "list": "search", "srsearch": f"{author_name} escritor" if lang == "es" else f"{author_name} writer",
                    "srlimit": 3, "format": "json"})
                for hit in (rs.json().get("query", {}).get("search", []) if rs.status_code == 200 else []):
                    if apellido and apellido in re.sub(r"[^a-záéíóúñü ]", "", hit.get("title", "").lower()).replace(" ", ""):
                        titulos.append((lang, hit["title"]))
            except Exception as e:
                print(f"[AUTOR] búsqueda {author_name} ({lang}): {e}")
        for lang, titulo in titulos:
            try:
                r = await c.get(f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{quote(titulo.replace(' ', '_'))}")
                if r.status_code != 200:
                    continue
                d = r.json()
                if d.get("type") == "disambiguation":
                    continue
                extract = d.get("extract", "")
                if not claves.search(f"{d.get('description', '')} {extract[:300]}"):
                    continue
                out = {"photo": (d.get("thumbnail") or {}).get("source") or ""}
                # Los años de vida suelen venir en la descripción corta: «escritora inglesa (1797-1851)»
                yrs = []
                for fuente in (d.get("description", ""), extract[:400]):
                    m = re.search(r"\(([^)]*\b(?:1[4-9]\d\d|20\d\d)\b[^)]*)\)", fuente)
                    yrs = re.findall(r"\b(1[4-9]\d\d|20\d\d)\b", m.group(1)) if m else []
                    if yrs:
                        break
                if yrs:
                    nac = int(yrs[0])
                    mur = int(yrs[1]) if len(yrs) > 1 and int(yrs[1]) >= nac + 10 else None
                    out["years"] = f"{nac}-{mur}" if mur else str(nac)
                return out
            except Exception as e:
                print(f"[AUTOR] {author_name} ({lang}): {e}")
    return {}


async def find_author_photo(author_name: str) -> str:
    """Solo la foto (compatibilidad)."""
    return (await find_author_info(author_name)).get("photo", "")


def isbn13_to_10(isbn13: str) -> str:
    """ISBN-13 con prefijo 978 → ISBN-10 (para las imágenes de portada de Amazon). '' si no se puede."""
    d = re.sub(r"[^0-9Xx]", "", isbn13 or "")
    if len(d) == 10:
        return d
    if len(d) != 13 or not d.startswith("978"):
        return ""
    core = d[3:12]
    chk = (11 - sum((10 - k) * int(x) for k, x in enumerate(core)) % 11) % 11
    return core + ("X" if chk == 10 else str(chk))


async def cover_by_isbn(isbn: str) -> str:
    """Carátula por ISBN (Open Library, imágenes de Amazon y Apple Books). '' si no hay."""
    code = re.sub(r"[^0-9Xx]", "", isbn or "")
    if not code:
        return ""
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"}) as c:
            u = f"https://covers.openlibrary.org/b/isbn/{code}-L.jpg?default=false"
            r = await c.get(u)
            if r.status_code == 200 and len(r.content) > 2500:
                return u
            i10 = isbn13_to_10(code)
            if i10:
                # El servidor de imágenes de Amazon (sin cuenta): si no hay portada devuelve un GIF de 1 píxel (< 2,5 KB)
                u = f"https://m.media-amazon.com/images/P/{i10}.01.L.jpg"
                r = await c.get(u)
                if r.status_code == 200 and len(r.content) > 2500:
                    return u
            r = await c.get("https://itunes.apple.com/lookup", params={"isbn": code, "country": "es"})
            if r.status_code == 200:
                for d in r.json().get("results", []):
                    if d.get("artworkUrl100"):
                        return re.sub(r"/\d+x\d+(bb)?\.", "/600x600bb.", d["artworkUrl100"])
    except Exception as e:
        print(f"[PORTADA] {code}: {e}")
    return ""
