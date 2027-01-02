"""
Bibliografía de un autor sin duplicados: una entrada por OBRA, aunque venga como nueva edición,
reedición con otro subtítulo o traducción a otro idioma.

Dos niveles:
  1. Sin IA (siempre): clave de título muy normalizada (sin tildes, sin «edición…», sin paréntesis)
     e ISBN compartido.
  2. Con IA (una llamada por cada ~80 títulos): agrupa traducciones y títulos distintos de la misma
     obra. Es conservadora: nunca une títulos con números de volumen distintos y, si la IA falla,
     se queda con lo del nivel 1.
Cada entrada conserva `aliases` (otros títulos) e `isbns` (todos los ISBN vistos) para poder
reconocerla después contra los libros de la biblioteca.
"""
import json
import re
import unicodedata

MAX_TITULO = 110
RC_VERSION = 3          # súbelo cuando cambien las reglas de limpieza para que se rehagan las bibliografías ya unificadas
_EDICION = re.compile(
    r"\b(nueva|nuevo|segunda|tercera|primera|edici[oó]n|edicion|ed\.|ilustrad[ao]|bolsillo|especial|"
    r"with bonus material|aniversario|revisad[ao]|ampliad[ao]|definitiv[ao]|edition|edizione|edition|tapa (dura|blanda)|"
    r"edici[oó]n conmemorativa|pocket|hardcover|paperback|versi[oó]n|cartonn?[ée])\b.*$",
    re.IGNORECASE,
)
_ARTICULOS = {"el", "la", "los", "las", "un", "una", "the", "a", "an", "le", "les", "l", "der", "die", "das", "il", "els", "les"}


def _sin_tildes(s: str) -> str:
    s = unicodedata.normalize("NFD", s or "")
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def title_key(title: str) -> str:
    """Clave de comparación de un título: misma obra en distintas ediciones ⇒ misma clave."""
    t = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", title or "")
    t = re.sub(r"\bt\s*/\s*d\b", " ", t, flags=re.I)                                   # «T/D» (tapa dura)
    m = re.match(r"^(.*?),\s*(el|la|los|las|un|una|the|le|les|il|l'|der|die|das)\s*$", t.strip(), re.I)   # «Laberinto de los espíritus, El»
    if m:
        t = f"{m.group(2)} {m.group(1)}"
    t = t.split(" / ")[0]
    t = re.sub(r"\s[-–—]\s.*$", "", t)                      # «Título - edición…»
    t = _EDICION.sub("", t)
    t = _sin_tildes(t.lower())
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    words = [w for w in t.split() if w]
    while words and words[0] in _ARTICULOS and len(words) > 1:
        words.pop(0)
    return " ".join(words)


def _numeros(title: str) -> tuple:
    """Números de volumen del título (arábigos y romanos sueltos): si difieren, son obras distintas."""
    t = _sin_tildes((title or "").lower())
    nums = re.findall(r"\b\d{1,2}\b", re.sub(r"\([^)]*\)", " ", t))
    rom = re.findall(r"\b(ii|iii|iv|vi|vii|viii|ix|x)\b", t)
    return tuple(nums + rom)


def _isbn13(isbn) -> str:
    d = re.sub(r"[^0-9Xx]", "", str(isbn or "")).upper()
    if len(d) == 13:
        return d
    if len(d) == 10 and re.fullmatch(r"\d{9}[\dX]", d):
        core = "978" + d[:9]
        check = (10 - sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(core)) % 10) % 10
        return core + str(check)
    return ""


def isbns_of(entry: dict) -> set:
    out = {_isbn13(x) for x in (entry.get("isbns") or [])}
    out.add(_isbn13(entry.get("isbn")))
    return {x for x in out if x}


def _merge(base: dict, other: dict) -> dict:
    """Une `other` en `base`: conserva el título de base, completa huecos y acumula alias e ISBN."""
    for k in ("cover_url", "synopsis", "isbn"):
        if other.get(k) and not base.get(k):
            base[k] = other[k]
    if other.get("year") and (not base.get("year") or other["year"] < base["year"]):
        base["year"] = other["year"]        # año más antiguo = primera publicación
    isbns = isbns_of(base) | isbns_of(other)
    if isbns:
        base["isbns"] = sorted(isbns)
    names = set(base.get("aliases") or []) | set(other.get("aliases") or [])
    if other.get("title") and other["title"] != base.get("title"):
        names.add(other["title"])
    names.discard(base.get("title"))
    if names:
        base["aliases"] = sorted(names)
    if base.get("descartada") and not other.get("descartada"):
        base.pop("descartada")
    if other.get("lang") == "es" and base.get("lang") != "es":
        base["lang"] = "es"
    if base.get("_libonly") or other.get("_libonly"):
        base["_libonly"] = bool(base.get("_libonly")) and bool(other.get("_libonly"))   # solo-biblioteca si TODOS lo son
    return base


_NO_ES_OBRA = re.compile(
    r"antolog|\blos mejores (cuentos|relatos)|\bobras? (completas|escogidas|selectas)|\b(cuentos|relatos) (completos|escogidos|selectos)|"
    r"maestros de la prosa|novelistas imprescindibles|traducid[oa] y adaptad|\badaptad[oa]\b|edici[oó]n (adaptada|escolar|bilingüe)|"
    r"\b(en )?c[oó]mic\b|graphic novel|audio ?(libro|book)|study guide|gu[ií]a de (estudio|lectura)|cuaderno de|"
    r"^(resumen|summary|an[aá]lisis|analysis|gu[ií]a|guide) (de|of)\b|\bcolecci[oó]n (de )?(cuentos|relatos)\b|\bbox(ed)? ?set\b|\bcomplete works\b|\bbooks? collection\b|\bcollection set\b|\bseries \d+ books\b|\bestoig\b|\bestuche\b|\s\+\s|\btrilog|\btetralog",
    re.IGNORECASE,
)


# Respuestas de la IA o de un catálogo coladas como si fueran títulos, y packs
_BASURA = re.compile(
    r"^el t[ií]tulo (oficial|en castellano|original|es\b)|no tiene (una )?traducci|^no (hay|existe) una traducci|^sin traducir\.?$|"
    r"^lo lamento|no est[aá] disponible en espa|\b\d[ -]?books?\b|\b2-in-1\b|\bdumpbin\b|three complete novels|megapack",
    re.IGNORECASE,
)


def no_es_obra(title: str, author: str = None) -> bool:
    """Antologías, adaptaciones, guías, homenajes… que figuran bajo el nombre del autor pero no son obras suyas."""
    t = title or ""
    if _NO_ES_OBRA.search(_sin_tildes(t)) or _NO_ES_OBRA.search(t) or _BASURA.search(t):
        return True
    a = _sin_tildes((author or "").lower()).strip()
    return len(a) >= 6 and a in _sin_tildes(t.lower())      # «… - Bram Stoker», «Los mejores cuentos de Bram Stoker»


def dedupe(entries: list, author: str = None) -> list:
    """Nivel 1: une por clave de título y por ISBN compartido; descarta lo que no es una obra. Conserva el orden de aparición."""
    out: list = []
    by_key: dict = {}
    by_isbn: dict = {}
    for e in entries:
        e = dict(e)
        key = title_key(e.get("title", ""))
        if not key or len(e.get("title", "")) > MAX_TITULO or no_es_obra(e.get("title", ""), author):
            continue   # vacío, una frase colada como título, o una antología/adaptación/guía
        hit = by_key.get(key)
        if hit is None:
            for i in isbns_of(e):
                if i in by_isbn:
                    cand = by_isbn[i]
                    if _numeros(cand.get("title")) == _numeros(e.get("title")):
                        hit = cand
                        break
        if hit is None:
            out.append(e)
            hit = e
            by_key[key] = e
        else:
            _merge(hit, e)
            by_key.setdefault(key, hit)
        for i in isbns_of(hit):
            by_isbn.setdefault(i, hit)
    return out


def _json_from(text: str):
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


async def cluster_with_ai(entries: list, author: str, call_ai, api_keys=None, chunk: int = 350, on_step=None, status: dict = None) -> list:
    """
    Nivel 2: une traducciones y títulos distintos de la misma obra. `call_ai(system, user, max_tokens, api_keys)`
    devuelve (texto, modelo). Ante cualquier fallo devuelve las entradas tal cual.
    """
    if len(entries) < 2:
        return entries
    items = sorted(entries, key=lambda e: title_key(e.get("title", "")))
    result: list = []
    for start in range(0, len(items), chunk):
        part = items[start:start + chunk]
        if len(part) < 2:
            result.extend(part)
            continue
        if on_step:
            on_step("Bibliografía del autor: uniendo traducciones y ediciones…")
        def _linea(i, e):
            lang = e.get("edlang") or e.get("lang") or ""
            return f"{i}. {e['title']}" + (f" ({e['year']})" if e.get("year") else "") + (f" [{lang}]" if lang else "")
        lista = "\n".join(_linea(i, e) for i, e in enumerate(part, 1))
        try:
            texto, _m = await call_ai(
                "Eres un bibliógrafo riguroso. Respondes SOLO con JSON válido.",
                f"Lista de libros atribuidos al autor «{author}»:\n{lista}\n\n"
                "Agrupa los números que son la MISMA obra: traducciones a otros idiomas (incluidos catalán, inglés, italiano, francés…), "
                "reediciones, nuevas ediciones o el mismo libro con otro título/subtítulo. Entre corchetes va el idioma cuando se conoce; "
                "la misma obra con el título original y su traducción (p. ej. «The Da Vinci Code» y «El código Da Vinci») ES un grupo. NO agrupes obras distintas aunque sean de la misma saga, "
                "ni volúmenes distintos, ni una obra con su adaptación o antología. Ante la duda, NO agrupes. "
                "Para cada grupo (mínimo 2 números) da el título canónico en castellano (edición de España; si no "
                "está traducido, el original).\n"
                "Además, en \"descartar\" pon los números que NO son una obra propia de este autor: libros de otro autor, "
                "antologías o recopilaciones hechas por terceros, libros colectivos, estudios sobre el autor, packs, cuadernos "
                "y entradas que no son un título. Ante la duda, NO descartes.\n"
                'Formato: {"grupos":[{"ids":[1,5],"titulo":"…"}],"descartar":[3,8]}  (si no hay, listas vacías)',
                max_tokens=8000, api_keys=api_keys,
            )
        except Exception as e:
            print(f"Bibliografía: sin IA para unir traducciones ({e})")
            if status is not None:
                status["ok"] = False
            result.extend(part)
            continue
        data = _json_from(texto)
        if data is None:                        # respuesta cortada o ilegible: no dar el autor por limpio
            if status is not None:
                status["ok"] = False
            result.extend(part)
            continue
        for i in data.get("descartar") or []:
            if str(i).isdigit() and 1 <= int(i) <= len(part):
                part[int(i) - 1] = {**part[int(i) - 1], "descartada": True}
        usados: set = set()
        for g in data.get("grupos") or []:
            try:
                ids = [int(i) for i in g.get("ids", [])]
            except Exception:
                continue
            ids = [i for i in ids if 1 <= i <= len(part) and i not in usados]
            if len(ids) < 2:
                continue
            if len({_numeros(part[i - 1]["title"]) for i in ids}) > 1:   # volúmenes distintos: no se unen
                continue
            usados.update(ids)
            miembros = [dict(part[i - 1]) for i in ids]
            # base: la entrada con más datos (ISBN y portada)
            miembros.sort(key=lambda e: (bool(e.get("isbn")) + bool(e.get("cover_url")) + bool(e.get("synopsis"))), reverse=True)
            base = miembros[0]
            canon = (g.get("titulo") or "").strip().strip('"')
            if canon and 1 < len(canon) < 150:
                if base["title"] != canon:
                    base.setdefault("aliases", [])
                    base["aliases"] = sorted(set(base["aliases"]) | {base["title"]})
                    base["title"] = canon
            for o in miembros[1:]:
                _merge(base, o)
            part[ids[0] - 1] = base
            for i in ids[1:]:
                part[i - 1] = None
        result.extend(e for e in part if e)
    return dedupe(result)   # una pasada final: el título canónico puede coincidir con otra entrada


def _parecido(a: str, b: str) -> float:
    import difflib
    return difflib.SequenceMatcher(None, a, b).ratio()


async def reconcile(entries: list, library_titles: list, author: str, call_ai, api_keys=None, on_step=None, status: dict = None) -> list:
    """
    Bibliografía limpia frente a la biblioteca del usuario: une ediciones y traducciones (también con los títulos de los libros
    que ya tiene, para que «La núvia gitana» o «La fiancée gitane» cuelguen de «La novia gitana»). Los libros de la biblioteca sin
    obra equivalente en la bibliografía no se añaden a ella.
    """
    lib = []
    for t in (library_titles or []):
        d = t if isinstance(t, dict) else {"title": t}
        if d.get("title") and d["title"].strip():
            lib.append({"title": d["title"], "year": d.get("year"), "lang": d.get("language"), "_libonly": True})
    todo = dedupe(list(entries) + lib, author)
    # Sin IA: títulos casi idénticos a uno de la biblioteca (p. ej. «La núvia gitana» / «La novia gitana»)
    libs = [e for e in todo if e.get("_libonly")]
    ids_lib = {id(e) for e in libs}
    resto = []
    for e in todo:
        if id(e) not in ids_lib:
            k = title_key(e["title"])
            cand = next((l for l in libs if len(k) >= 8 and _numeros(l["title"]) == _numeros(e["title"])
                         and _parecido(k, title_key(l["title"])) >= 0.88), None)
            if cand:
                _merge(cand, e)
                continue
        resto.append(e)
    todo = await cluster_with_ai(resto, author, call_ai, api_keys=api_keys, on_step=on_step, status=status)
    ok = status is None or status.get("ok", True)
    out = []
    for e in todo:
        if e.pop("_libonly", False) and not e.get("descartada"):
            continue
        if ok:
            e["rc"] = RC_VERSION   # ya unificada con la IA (con estas reglas): no hace falta repetirlo cada día
        out.append(e)
    return out
