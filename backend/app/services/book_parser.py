"""
Phase 2: Parse book structure - detect parts and chapters.
Supports PDF (via PyMuPDF TOC + heuristics) and EPUB (via ebooklib).
"""
import os
import re
from typing import Optional
import fitz  # PyMuPDF


CHAPTER_PATTERNS = [
    r"^(cap[íi]tulo|chapter|capítulo)\s+(\d+|[ivxlcdm]+)[:\.\-\s]*(.*)",
    r"^(parte|part)\s+(\d+|[ivxlcdm]+)[:\.\-\s]*(.*)",
    r"^(\d+)[:\.\-\s]+(.+)$",
    r"^([IVXLCDM]+)[:\.\-\s]+(.+)$",
]

PART_PATTERNS = [
    r"^(parte|part|libro|book|sección|section)\s+(\d+|[ivxlcdm]+)[:\.\-\s]*(.*)",
]


async def parse_book_structure(file_path: str, file_type: str) -> dict:
    if file_type == "pdf":
        return await parse_pdf(file_path)
    elif file_type == "epub":
        return await parse_epub(file_path)
    return {"parts": [], "chapters": []}


MAX_CHAPTER_CHARS = 150000

DRM_MSG = ("El archivo tiene DRM (protección de copia) y no se puede leer. Sube una copia sin DRM: "
           "el análisis no puede abrir el contenido cifrado y no se gasta cuota de IA intentándolo.")
ILEGIBLE_MSG = ("El texto del archivo es ilegible (letras corruptas o cifradas; suele ser DRM o una mala conversión). "
                "Sube otra copia del libro.")


def detect_drm(file_path: str, file_type: str):
    """Mensaje si el archivo está protegido con DRM (EPUB cifrado de Adobe/Kobo…, PDF con contraseña); None si se puede leer."""
    try:
        if file_type == "epub":
            import zipfile
            with zipfile.ZipFile(file_path) as z:
                names = set(z.namelist())
                if "META-INF/rights.xml" in names:
                    return DRM_MSG
                if "META-INF/encryption.xml" in names:
                    xml = z.read("META-INF/encryption.xml").decode("utf8", "ignore")
                    # La ofuscación de fuentes (IDPF/Adobe) NO es DRM; cifrar capítulos o imágenes sí
                    for uri in re.findall(r'<(?:\w+:)?CipherReference[^>]*URI="([^"]+)"', xml):
                        if re.search(r"\.(x?html?|xml|css|jpe?g|png|gif)$", uri, re.I):
                            return DRM_MSG
        elif file_type == "pdf":
            doc = fitz.open(file_path)
            if doc.needs_pass:
                return DRM_MSG
    except Exception:
        return None
    return None


def texto_ilegible(chapters: list):
    """Mensaje si el texto extraído no parece texto (muy pocas letras): DRM no detectado o codificación rota."""
    muestra = [c.get("text", "") for c in chapters if len(c.get("text", "")) > 500][:8]
    if not muestra:
        return None
    letras = sum(ch.isalpha() or ch.isspace() for t in muestra for ch in t[:3000])
    total = sum(len(t[:3000]) for t in muestra)
    return ILEGIBLE_MSG if total and letras / total < 0.7 else None

JUNK_TITLE = re.compile(
    r"^\s*(portada|cubierta|cover|sinopsis|cr[eé]ditos|copyright|legal|agradecimientos?|acknowledg|dedicatoria|"
    r"sobre el autor|about the author|del mismo autor|otros t[ií]tulos|[ií]ndice|contenido|table of contents|"
    r"toc|colof[oó]n|notas?|bibliograf[ií]a|title page|p[aá]gina de t[ií]tulo|t[ií]tulo)\s*$",
    re.IGNORECASE,
)


def _is_junk(title: str, text: str) -> bool:
    """Páginas de portada, créditos, índice… (solo si son cortas: nunca se descarta contenido largo)."""
    return bool(JUNK_TITLE.match(title or "")) and len(text or "") < 4000


async def parse_pdf(file_path: str) -> dict:
    doc = fitz.open(file_path)
    parts = []
    chapters = []

    toc = [t for t in doc.get_toc() if t[1].strip() and isinstance(t[2], int) and t[2] > 0]
    if toc:
        current_part = None
        for i, (level, title, page) in enumerate(toc):
            title_clean = re.sub(r"\s+", " ", title).strip()
            next_level = toc[i + 1][0] if i + 1 < len(toc) else level
            is_part = any(re.match(p, title_clean, re.IGNORECASE) for p in PART_PATTERNS)

            # Una entrada con hijos es una parte/sección, no un capítulo
            if next_level > level or (level == 1 and is_part):
                current_part = title_clean
                parts.append({"title": title_clean, "page": page})
                continue

            end = max(page, _next_page(toc, i, doc.page_count))
            text = _extract_page_range(doc, page, end)
            if _is_junk(title_clean, text) or len(text.strip()) < 200:
                continue
            chapters.append({
                "title": title_clean,
                "part": current_part,
                "page_start": page,
                "page_end": end,
                "text": text,
                "order": len(chapters),
            })

    # Sin índice utilizable: se buscan títulos de capítulo en las páginas
    if len(chapters) < 2 and doc.page_count > 40:
        chapters = _heuristic_chapter_detection(doc)

    doc.close()
    return {"parts": parts, "chapters": chapters}


def _next_page(toc, idx, max_pages):
    if idx + 1 < len(toc):
        return toc[idx + 1][2] - 1
    return max_pages


def _extract_page_range(doc, start: int, end: int, max_chars: int = MAX_CHAPTER_CHARS) -> str:
    text_parts = []
    total = 0
    for page_num in range(max(0, start - 1), min(end, doc.page_count)):
        page_text = doc[page_num].get_text()
        text_parts.append(page_text)
        total += len(page_text)
        if total > max_chars:
            break
    return "\n".join(text_parts)[:max_chars]


def _heuristic_chapter_detection(doc) -> list:
    """Detect chapters by scanning for heading-like text on pages."""
    chapters = []
    current_chapter = None
    current_text = []
    order = 0

    for page_num in range(doc.page_count):
        page = doc[page_num]
        blocks = page.get_text("dict")["blocks"]

        for block in blocks:
            if block["type"] != 0:  # text block
                continue
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    text = span["text"].strip()
                    size = span["size"]

                    if size >= 14 and len(text) > 2 and len(text) < 100:
                        for pattern in CHAPTER_PATTERNS:
                            if re.match(pattern, text, re.IGNORECASE):
                                # Save previous
                                if current_chapter:
                                    current_chapter["text"] = "\n".join(current_text)[:MAX_CHAPTER_CHARS]
                                    chapters.append(current_chapter)

                                current_chapter = {
                                    "title": text,
                                    "part": None,
                                    "page_start": page_num + 1,
                                    "page_end": page_num + 1,
                                    "order": order,
                                }
                                current_text = []
                                order += 1
                                break

        if current_chapter:
            current_text.append(page.get_text())
            current_chapter["page_end"] = page_num + 1

    if current_chapter:
        current_chapter["text"] = "\n".join(current_text)[:MAX_CHAPTER_CHARS]
        chapters.append(current_chapter)

    # Fallback: if no chapters found, treat whole book as one chunk
    if not chapters:
        full_text = ""
        for page_num in range(min(doc.page_count, 500)):
            full_text += doc[page_num].get_text()
            if len(full_text) > 100000:
                break
        chapters = [{"title": "Contenido completo", "part": None,
                     "page_start": 1, "page_end": doc.page_count,
                     "text": full_text[:MAX_CHAPTER_CHARS], "order": 0}]

    return chapters


def _flatten_toc(toc, out=None):
    """Aplana el índice del EPUB en [(título, archivo, ancla)] respetando el orden."""
    import ebooklib
    from ebooklib import epub
    out = [] if out is None else out
    for node in toc:
        if isinstance(node, (tuple, list)):
            head, children = node[0], node[1] if len(node) > 1 else []
            _flatten_toc([head], out)
            _flatten_toc(children, out)
        elif isinstance(node, epub.Link) or hasattr(node, "href"):
            href = (node.href or "").split("#")
            out.append((re.sub(r"\s+", " ", node.title or "").strip(), href[0], href[1] if len(href) > 1 else ""))
    return out


def _html_text(html: str) -> str:
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["nav", "script", "style"]):
        tag.decompose()
    return soup.get_text(separator="\n", strip=True)


def _split_by_anchors(html: str, anchors: list) -> list:
    """Trocea el HTML de un archivo por los identificadores indicados (en orden de aparición)."""
    pos = []
    for a in anchors:
        m = re.search(r"""id\s*=\s*["']%s["']""" % re.escape(a), html)
        pos.append(html.rfind("<", 0, m.start()) if m else -1)
    return pos


async def parse_epub(file_path: str) -> dict:
    """
    Capítulos según el índice (TOC) del EPUB; los archivos internos que no figuran en el índice
    (cortes de página, notas…) se unen al capítulo anterior en lugar de contar como capítulos.
    """
    import ebooklib
    from ebooklib import epub
    from bs4 import BeautifulSoup

    book = epub.read_epub(file_path)

    # Documentos en orden de lectura
    docs = []
    for idref, _linear in book.spine:
        item = book.get_item_with_id(idref)
        if item is not None and item.get_type() == ebooklib.ITEM_DOCUMENT:
            docs.append(item)
    if not docs:
        docs = list(book.get_items_of_type(ebooklib.ITEM_DOCUMENT))

    def norm(h):
        return os.path.basename((h or "").split("#")[0])

    toc_entries = _flatten_toc(book.toc)
    by_file = {}
    for title, href, frag in toc_entries:
        by_file.setdefault(norm(href), []).append((title, frag))
    has_toc = len(by_file) >= 2

    chapters, parts = [], []
    current = None

    def start(title, text):
        nonlocal current
        current = {"title": title or "Capítulo", "part": None, "page_start": None, "page_end": None,
                   "text": text, "order": len(chapters)}
        chapters.append(current)

    for item in docs:
        name = norm(item.get_name())
        if "nav" in (getattr(item, "properties", None) or []):
            continue
        raw = item.get_content().decode("utf-8", errors="ignore")
        soup = BeautifulSoup(raw, "html.parser")
        head = soup.find(["h1", "h2", "h3"])
        own_title = re.sub(r"\s+", " ", head.get_text(" ", strip=True)).strip() if head else ""
        entries = by_file.get(name, [])

        # Varias entradas del índice dentro del mismo archivo: se trocea por anclas
        anchored = [(t, f) for t, f in entries if f]
        if len(entries) > 1 and len(anchored) >= len(entries) - 1:
            anchors = [f for _t, f in entries if f]
            pos = _split_by_anchors(raw, anchors)
            cuts = [(p, entries[[e[1] for e in entries].index(a)][0]) for a, p in zip(anchors, pos) if p >= 0]
            cuts.sort()
            if cuts:
                if cuts[0][0] > 0 and current is not None:
                    current["text"] += "\n" + _html_text(raw[:cuts[0][0]])
                for k, (p, t) in enumerate(cuts):
                    q = cuts[k + 1][0] if k + 1 < len(cuts) else len(raw)
                    txt = _html_text(raw[p:q])
                    start(t, txt)
                continue

        text = _html_text(raw)
        if entries:
            title = entries[0][0] or own_title or name
            if _is_junk(title, text):
                continue
            start(title, text)
        elif has_toc:
            # Archivo fuera del índice: continuación del capítulo anterior
            if current is not None:
                current["text"] += "\n" + text
            elif len(text) >= 1500 and not _is_junk(own_title, text):
                start(own_title or "Inicio", text)
        else:
            # EPUB sin índice: nuevo capítulo solo si el archivo tiene título y cuerpo suficiente
            if current is not None and (len(text) < 1500 or (not own_title and len(text) < 6000)):
                current["text"] += "\n" + text
            elif not _is_junk(own_title, text):
                start(own_title or name, text)

    # Limpieza final: apartados vacíos fuera, texto acotado y orden renumerado
    final = []
    for c in chapters:
        c["text"] = c["text"].strip()
        if len(c["text"]) < 200:
            continue
        c["text"] = c["text"][:MAX_CHAPTER_CHARS]
        c["order"] = len(final)
        final.append(c)
    return {"parts": parts, "chapters": final}
