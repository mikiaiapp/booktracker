"""
Búsqueda de carátula, sinopsis e ISBN en tiendas online de libros (Amazon.es y TodosTusLibros).

Sirve de complemento a Open Library y Google Books, que suelen fallar con novedades y libros
en español. Son consultas puntuales (una búsqueda y una o dos fichas por libro), con cabeceras
de navegador; cualquier fallo se ignora y el análisis sigue con lo que haya.
"""
import asyncio
import html
import re
import unicodedata
from typing import Optional
from urllib.parse import quote_plus

import httpx

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/124.0.0.0 Safari/537.36",
    "Accept-Language": "es-ES,es;q=0.9",
    "Accept": "text/html,application/xhtml+xml",
}
_STOP = {"el", "la", "los", "las", "de", "del", "un", "una", "y", "en", "a", "the", "of", "and"}


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFD", (s or "").lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9 ]+", " ", s)


def _tokens(s: str) -> set:
    return {t for t in _norm(s).split() if t not in _STOP and len(t) > 1}


def _same_title(found: str, wanted: str) -> bool:
    """El título buscado está entero en el encontrado (sin lo que vaya entre paréntesis o tras «:»)."""
    found = re.sub(r"\(.*?\)|\[.*?\]", " ", found or "")
    found = re.split(r"\s[:\-–—]\s", found)[0]
    w, f = _tokens(wanted), _tokens(found)
    return bool(w) and w <= f and len(f - w) <= 2


def _same_author(text: str, author: Optional[str]) -> bool:
    if not author:
        return True
    parts = [p for p in _norm(author).split() if len(p) > 2]
    return bool(parts) and parts[-1] in _norm(text)


def _clean(text: str) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", text or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return re.sub(r"\s+([,.;:])", r"\1", text)


def isbn10_to_13(isbn10: str) -> Optional[str]:
    if not re.fullmatch(r"\d{9}[\dXx]", isbn10 or ""):
        return None
    core = "978" + isbn10[:9]
    check = (10 - sum(int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(core)) % 10) % 10
    return core + str(check)


# ── Amazon.es ────────────────────────────────────────────────────────────────

def _parse_amazon_product(s: str, asin: str, title: str, author: Optional[str]) -> dict:
    """Carátula, sinopsis e ISBN de una ficha de Amazon.es; {} si no es el libro buscado."""
    mt = re.search(r'id="productTitle"[^>]*>([^<]+)', s)
    if not mt or not _same_title(html.unescape(mt.group(1)), title):
        return {}
    byline = re.search(r'id="bylineInfo".*?</div>', s, re.S)
    if not _same_author(_clean(byline.group(0)) if byline else s[:20000], author):
        return {}
    out = {"source": "Amazon.es", "isbn": isbn10_to_13(asin)}
    mc = re.search(r'"hiRes":"([^"]+)"', s) or re.search(r'data-old-hires="([^"]+)"', s)
    if mc:
        out["cover_url"] = mc.group(1)
    start = s.find('<div id="bookDescription_feature_div"')
    if start >= 0:
        seg = s[start:start + 15000]
        seg = re.sub(r"<script.*?</script>|<style.*?</style>", "", seg, flags=re.S)
        seg = seg[seg.find(">") + 1:]                      # dentro del widget, tras su etiqueta de apertura
        nxt = seg.find('_feature_div"')                     # principio del siguiente widget
        if nxt > 0:
            seg = seg[:seg.rfind("<", 0, nxt)]
        text = _clean(seg)
        text = re.sub(r"\s*(Leer más|Ver más|Read more).*$", "", text)
        if len(text) > 150:
            out["synopsis"] = text
    return out


async def _get(client: httpx.AsyncClient, url: str) -> httpx.Response:
    """GET con un reintento si la tienda responde con un límite temporal (429/503)."""
    r = await client.get(url)
    if r.status_code in (429, 503):
        await asyncio.sleep(4)
        r = await client.get(url)
    if r.status_code != 200:
        print(f"[WEB] {url[:70]} -> HTTP {r.status_code}")
    return r


async def _amazon(client: httpx.AsyncClient, title: str, author: Optional[str]) -> dict:
    q = quote_plus(f"{title} {author or ''}".strip())
    r = await _get(client, f"https://www.amazon.es/s?k={q}&i=stripbooks")
    if r.status_code != 200:
        return {}
    asins = []
    for m in re.finditer(r'href="/[^"]*?/dp/(\d{9}[\dXx])[/?"]', r.text):  # ASIN numérico = ISBN-10 (libro en papel)
        if m.group(1) not in asins:
            asins.append(m.group(1))
    for asin in asins[:3]:
        p = await _get(client, f"https://www.amazon.es/dp/{asin}")
        if p.status_code != 200:
            continue
        out = _parse_amazon_product(p.text, asin, title, author)
        if out:
            return out
    return {}


# ── TodosTusLibros ───────────────────────────────────────────────────────────

async def _todostuslibros(client: httpx.AsyncClient, title: str, author: Optional[str]) -> dict:
    q = quote_plus(f"{title} {author or ''}".strip())
    r = await _get(client, f"https://www.todostuslibros.com/busquedas?keyword={q}")
    if r.status_code != 200:
        return {}
    seen = []
    for m in re.finditer(r'href="(https://www\.todostuslibros\.com/libros/([a-z0-9-]+)_(97[89][\d-]{10,14}))"', r.text):
        if m.group(1) not in [x[0] for x in seen]:
            seen.append((m.group(1), m.group(2), m.group(3)))
    for url, slug, isbn in seen[:8]:
        if not _same_title(slug.replace("-", " "), title):
            continue
        p = await _get(client, url)
        if p.status_code != 200:
            continue
        s = p.text
        head = re.search(r"<title>(.*?)</title>", s, re.S)
        if not _same_author(_clean(head.group(1)) if head else "", author):
            continue
        out = {"source": "TodosTusLibros", "isbn": isbn.replace("-", "")}
        mc = re.search(r'<meta property="og:image" content="([^"]+)"', s)
        if mc:
            out["cover_url"] = mc.group(1)
        ms = re.search(r'class="synopsis-long"[^>]*>(.*?)</div>', s, re.S) or re.search(r'class="synopsis-short"[^>]*>(.*?)</div>', s, re.S)
        if ms and len(_clean(ms.group(1))) > 150:
            out["synopsis"] = _clean(ms.group(1))
        return out
    return {}


async def search_web_sources(title: str, author: Optional[str] = None) -> dict:
    """
    Primera tienda que reconozca el libro (mismo título y autor) con carátula y/o sinopsis.
    Devuelve {cover_url, synopsis, isbn, source} con lo que haya, o {} si ninguna lo tiene.
    """
    best: dict = {}
    async with httpx.AsyncClient(timeout=25, follow_redirects=True, headers=_HEADERS) as client:
        for fn in (_amazon, _todostuslibros):
            try:
                res = await fn(client, title, author)
            except Exception as e:
                print(f"[WEB] {fn.__name__}: {e}")
                continue
            if not res:
                continue
            for k, v in res.items():
                if v and not best.get(k):
                    best[k] = v
            if best.get("cover_url") and best.get("synopsis"):
                break
    if best:
        print(f"[WEB] «{title}»: {best.get('source')} (portada={bool(best.get('cover_url'))}, sinopsis={len(best.get('synopsis') or '')})")
    return best
