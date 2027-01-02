"""
Capa de IA de BookTracker.

Los modelos salen de los AJUSTES del usuario: el modelo preferido va primero y,
si falla o se agota su cuota, se prueban los demás modelos de los proveedores
cuya clave haya configurado el usuario. El catálogo se pregunta a cada proveedor
(no hay nombres de modelos fijos en el código salvo un último recurso si el
proveedor no responde).
"""
import hashlib
import json
import re
import time
import asyncio
from typing import List, Optional, Tuple

import httpx


# ── Errores ───────────────────────────────────────────────────────────────────

class AIError(ValueError):
    """Fallo de IA que no se arregla esperando (clave mala, respuesta inservible…)."""


class AIQuotaError(AIError):
    """Todos los modelos disponibles están sin cuota: reintentar pasado `wait_seconds`."""
    def __init__(self, message: str, wait_seconds: int = 600):
        super().__init__(message)
        self.wait_seconds = int(wait_seconds)


# ── Utilidades de texto ───────────────────────────────────────────────────────

def _ck(v) -> str:
    return str(v or "").strip().strip('"').strip("'")


def _compress_text(text: str, limit: int = 15000) -> str:
    if not text:
        return ""
    clean = re.sub(r'\s+', ' ', text).strip()
    return clean[:limit]


def _split_text(text: str, size: int) -> List[str]:
    """Trocea por párrafos/frases sin pasar de `size` caracteres por trozo."""
    text = (text or "").strip()
    if len(text) <= size:
        return [text] if text else []
    pieces, cur = [], ""
    for para in re.split(r'(?<=[\.\!\?\n])\s+', text):
        while len(para) > size:
            if cur:
                pieces.append(cur)
                cur = ""
            pieces.append(para[:size])
            para = para[size:]
        if len(cur) + len(para) + 1 > size:
            pieces.append(cur)
            cur = para
        else:
            cur = f"{cur} {para}".strip()
    if cur:
        pieces.append(cur)
    return pieces


def _ui_log(user_id, book_id, model, msg=None):
    """Enseña en la UI qué modelo se usa y qué hace ahora (sin pisar el mensaje de la fase)."""
    if not (user_id and book_id):
        return
    try:
        from app.workers.queue_manager import update_progress
        update_progress(user_id, book_id, None, None, "", model=model or "", detail=msg if msg is not None else None)
    except Exception as e:
        print(f"[IA] No se pudo actualizar el progreso: {e}")


# ── Catálogo de modelos (según las claves del usuario) ────────────────────────

GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/openai/"
GROQ_BASE = "https://api.groq.com/openai/v1"

# Último recurso si un proveedor no responde al listar modelos.
_LAST_RESORT = {
    "gemini": ("gemini-2.5-flash", 1_000_000),
    "groq": ("llama-3.3-70b-versatile", 128_000),
    "openai": ("gpt-4o-mini", 128_000),
}
_OPENAI_CTX = [("gpt-4.1", 1_000_000), ("gpt-5", 400_000), ("gpt-4o", 128_000)]
_CHAR_CAP = {"gemini": 400_000, "openai": 300_000, "groq": 18_000}

_CATALOG = {"models": [], "ts": 0.0, "hash": "", "ttl": 0}
_DISCOVERY_ERRORS: dict = {}
_BLACKLIST: dict = {}  # "hashclave:modelo" -> (expira, mensaje, tipo)


def _keys_of(api_keys: Optional[dict]) -> dict:
    api_keys = api_keys or {}
    return {p: _ck(api_keys.get(p)) for p in ("gemini", "groq", "openai")}


def _guess_provider(model: str) -> str:
    m = model.lower()
    if "/" in m:
        return "groq"
    if m.startswith("gemini") or m.startswith("models/gemini"):
        return "gemini"
    if m.startswith(("gpt", "o1", "o3", "o4", "chatgpt")):
        return "openai"
    return "groq"


def _gemini_entry(raw: dict) -> Optional[dict]:
    mid = str(raw.get("name", "")).replace("models/", "")
    if "generateContent" not in (raw.get("supportedGenerationMethods") or []):
        return None
    m = re.match(r"gemini-(\d+(?:\.\d+)?)-(flash-lite|flash|pro)(.*)$", mid)
    if not m:
        return None
    suffix = m.group(3)
    if any(x in suffix for x in ("image", "tts", "live", "audio", "thinking", "robotics", "computer", "embedding")):
        return None
    score = float(m.group(1)) * 20 + {"flash": 8, "pro": 5, "flash-lite": 2}[m.group(2)]
    if "preview" in suffix or "exp" in suffix:
        score -= 6
    if re.search(r"-\d{3}$|-\d{2}-\d{2}$", suffix):
        score -= 3  # versiones fechadas: preferimos el alias estable
    return {"provider": "gemini", "id": mid, "score": score, "ctx": raw.get("inputTokenLimit") or 1_000_000}


def _groq_entry(raw: dict) -> Optional[dict]:
    mid = str(raw.get("id", ""))
    low = mid.lower()
    if any(x in low for x in ("whisper", "guard", "tts", "playai", "orpheus", "allam", "safeguard", "compound")):
        return None
    if raw.get("active") is False:
        return None
    score = 30
    if "llama-3.3-70b" in low: score = 100
    elif "gpt-oss-120b" in low: score = 98
    elif "llama-4" in low: score = 95
    elif "qwen" in low: score = 90
    elif "gpt-oss-20b" in low: score = 80
    elif "llama-3.1-8b" in low: score = 60
    return {"provider": "groq", "id": mid, "score": score, "ctx": raw.get("context_window") or 128_000}


def _openai_entry(raw: dict) -> Optional[dict]:
    mid = str(raw.get("id", ""))
    low = mid.lower()
    if not re.match(r"^(gpt-4o|gpt-4\.1|gpt-5)", low):
        return None
    if any(x in low for x in ("audio", "realtime", "transcribe", "tts", "image", "search", "chat-latest", "codex", "instruct")):
        return None
    if re.search(r"-\d{4}-\d{2}-\d{2}$", low):
        return None  # snapshots fechados
    score = 40
    if "gpt-4.1-mini" in low: score = 90
    elif "gpt-5-mini" in low: score = 88
    elif "gpt-4o-mini" in low: score = 85
    elif low in ("gpt-4.1", "gpt-4o", "gpt-5"): score = {"gpt-4.1": 80, "gpt-4o": 78, "gpt-5": 75}[low]
    ctx = next((c for pref, c in _OPENAI_CTX if low.startswith(pref)), 128_000)
    return {"provider": "openai", "id": mid, "score": score, "ctx": ctx}


async def _discover_provider(prov: str, key: str) -> List[dict]:
    async with httpx.AsyncClient(timeout=20) as client:
        if prov == "gemini":
            r = await client.get("https://generativelanguage.googleapis.com/v1beta/models",
                                 params={"pageSize": 200}, headers={"x-goog-api-key": key})
            parse, path = _gemini_entry, "models"
        elif prov == "groq":
            r = await client.get(f"{GROQ_BASE}/models", headers={"Authorization": f"Bearer {key}"})
            parse, path = _groq_entry, "data"
        else:
            r = await client.get("https://api.openai.com/v1/models", headers={"Authorization": f"Bearer {key}"})
            parse, path = _openai_entry, "data"
    if r.status_code != 200:
        raise AIError(f"{prov}: HTTP {r.status_code} {r.text[:200]}")
    out = []
    for raw in r.json().get(path, []):
        e = parse(raw)
        if e:
            out.append(e)
    return out


async def _discover(keys: dict, force: bool = False) -> List[dict]:
    """Catálogo de modelos de los proveedores con clave. Caché de 24 h (10 min si hubo errores)."""
    global _CATALOG
    h = hashlib.sha256("|".join(f"{p}:{keys[p]}" for p in sorted(keys)).encode()).hexdigest()[:16]
    if (not force and _CATALOG["models"] and _CATALOG["hash"] == h
            and time.time() - _CATALOG["ts"] < _CATALOG["ttl"]):
        return _CATALOG["models"]

    provs = [p for p in ("gemini", "groq", "openai") if keys.get(p)]
    results = await asyncio.gather(*[_discover_provider(p, keys[p]) for p in provs], return_exceptions=True)
    models, had_error = [], False
    for prov, res in zip(provs, results):
        if isinstance(res, Exception) or not res:
            had_error = True
            _DISCOVERY_ERRORS[prov] = str(res) if isinstance(res, Exception) else "sin modelos"
            print(f"[IA] No se pudo listar {prov}: {_DISCOVERY_ERRORS[prov]}")
            mid, ctx = _LAST_RESORT[prov]
            models.append({"provider": prov, "id": mid, "score": 10, "ctx": ctx, "fallback": True})
        else:
            _DISCOVERY_ERRORS.pop(prov, None)
            models.extend(res)
    models.sort(key=lambda m: m["score"], reverse=True)
    _CATALOG = {"models": models, "ts": time.time(), "hash": h, "ttl": 600 if had_error else 86400}
    top = ", ".join(m["provider"] + "/" + m["id"] for m in models[:6])
    print(f"[IA] Catálogo: {len(models)} modelos ({top}…)")
    return models


async def _get_dynamic_hierarchy(keys: dict, force: bool = False) -> List[Tuple[str, str]]:
    """Compatibilidad con api/users.py: lista (proveedor, modelo) ordenada por preferencia."""
    models = await _discover(_keys_of(keys), force)
    return [(m["provider"], m["id"]) for m in models]


async def list_available_models(keys: dict, force: bool = False) -> List[dict]:
    """Para la pantalla de Ajustes: modelos reales de cada proveedor con clave."""
    models = await _discover(_keys_of(keys), force)
    return [{"provider": m["provider"], "id": m["id"], "ctx": m["ctx"]} for m in models]


async def _get_queue(api_keys: Optional[dict], skip_fallback: bool = False) -> List[dict]:
    """Modelo de Ajustes primero; luego el resto de los modelos de sus proveedores."""
    keys = _keys_of(api_keys)
    catalog = await _discover(keys)
    pref = _ck((api_keys or {}).get("preferred_model")).lower().replace("models/", "")
    queue: List[dict] = []
    if pref:
        hit = next((m for m in catalog if m["id"].lower() == pref), None)
        if hit:
            queue.append(hit)
        else:
            prov = _guess_provider(pref)
            if keys.get(prov):
                if skip_fallback:
                    queue.append({"provider": prov, "id": pref, "score": 0, "ctx": None})
                else:
                    best = next((m for m in catalog if m["provider"] == prov), None)
                    if best:
                        print(f"[IA] El modelo '{pref}' de Ajustes no está disponible en {prov}; se usa {best['id']}.")
                        queue.append(best)
    if not skip_fallback:
        per_prov: dict = {}
        for m in catalog:
            if m in queue:
                continue
            if per_prov.get(m["provider"], 0) >= 8:
                continue
            per_prov[m["provider"]] = per_prov.get(m["provider"], 0) + 1
            queue.append(m)
    return queue


def _bk(keys: dict, m: dict) -> str:
    tok = keys.get(m["provider"], "")
    return f"{hashlib.sha256(tok.encode()).hexdigest()[:8]}:{m['id']}"


def _model_chars(m: dict) -> int:
    ctx = m.get("ctx") or 128_000
    return int(min(ctx * 3 * 0.6, _CHAR_CAP.get(m["provider"], 18_000)))


async def _budget(api_keys: Optional[dict]) -> int:
    """Caracteres de entrada que admite con holgura el primer modelo utilizable."""
    try:
        keys = _keys_of(api_keys)
        now = time.time()
        for m in await _get_queue(api_keys):
            ent = _BLACKLIST.get(_bk(keys, m))
            if not ent or ent[0] <= now:
                return _model_chars(m)
    except Exception as e:
        print(f"[IA] No se pudo calcular el presupuesto de contexto: {e}")
    return 18_000


# ── Llamada a un modelo ───────────────────────────────────────────────────────

async def _complete(m: dict, token: str, system: str, user: str, max_tokens: int) -> str:
    from openai import AsyncOpenAI
    prov, mid = m["provider"], m["id"]
    base = {"gemini": GEMINI_BASE, "groq": GROQ_BASE}.get(prov)
    kwargs = {}
    if prov == "openai" and re.match(r"(gpt-5|o\d)", mid.lower()):
        kwargs["max_completion_tokens"] = max_tokens * 3  # los de razonamiento gastan tokens pensando
    elif prov == "gemini":
        v = re.match(r"gemini-(\d+(?:\.\d+)?)", mid)
        kwargs["max_tokens"] = max_tokens * 2 if (v and float(v.group(1)) >= 2.5) else max_tokens
    else:
        kwargs["max_tokens"] = max_tokens
    async with AsyncOpenAI(api_key=token, base_url=base, timeout=180, max_retries=0) as client:
        msgs = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        if prov == "gemini":
            # Los Gemini recientes «piensan» antes de responder (decenas de segundos por llamada); para
            # resumir y extraer no hace falta: esfuerzo bajo. Si el modelo no admite el parámetro, se repite sin él.
            try:
                resp = await client.chat.completions.create(model=mid, messages=msgs,
                                                            extra_body={"reasoning_effort": "low"}, **kwargs)
            except Exception as e:
                if getattr(e, "status_code", None) != 400:
                    raise
                print(f"[IA] {mid} no admite reasoning_effort, se repite sin él")
                resp = await client.chat.completions.create(model=mid, messages=msgs, **kwargs)
        else:
            resp = await client.chat.completions.create(model=mid, messages=msgs, **kwargs)
    text = resp.choices[0].message.content if resp.choices else None
    if not text or not text.strip():
        raise ValueError("Respuesta vacía del API")
    return text


def _secs_to_daily_reset(prov: str) -> int:
    """Segundos hasta que se restablece la cuota diaria: Gemini a medianoche del Pacífico, Groq/OpenAI a medianoche UTC."""
    import datetime as dt
    now = dt.datetime.now(dt.timezone.utc)
    tz = dt.timezone.utc
    if prov == "gemini":
        try:
            from zoneinfo import ZoneInfo
            tz = ZoneInfo("America/Los_Angeles")
        except Exception:
            tz = dt.timezone(dt.timedelta(hours=-8))
    loc = now.astimezone(tz)
    nxt = (loc + dt.timedelta(days=1)).replace(hour=0, minute=2, second=0, microsecond=0)
    return max(3600 // 2, int((nxt - loc).total_seconds()))


def segundos_hasta_cuota() -> int:
    """Segundos hasta que el primer modelo sin cuota vuelva a estar disponible (0 si no hay ninguno bloqueado por cuota)."""
    ahora = time.time()
    esperas = [v[0] - ahora for v in _BLACKLIST.values() if v[0] > ahora and len(v) > 2 and v[2] == "quota"]
    return int(min(esperas)) + 5 if esperas else 0


def _quota_wait(err: str, prov: str) -> Tuple[int, bool]:
    """(segundos de espera, límite diario) a partir del mensaje de error."""
    wait = 0
    m = re.search(r"(?:try again|retry) in (?:(\d+)m)?\s*([\d\.]+)s", err)
    if m:
        wait = int(m.group(1) or 0) * 60 + int(float(m.group(2)))
    else:
        m = re.search(r"retrydelay\W+(\d+)s", err)
        if m:
            wait = int(m.group(1))
    daily = any(x in err for x in ("per day", "daily", "tpd", "rpd"))
    if daily:
        wait = max(wait, _secs_to_daily_reset(prov))
    return min(max(wait, 30 if prov == "groq" else 60) + 2, 11 * 3600), daily


async def _heartbeat(user_id, book_id, model):
    """Mientras el modelo piensa, renueva el aviso cada 5 s para que se vea que no está parado."""
    t0 = time.time()
    try:
        while True:
            await asyncio.sleep(5)
            _ui_log(user_id, book_id, model, f"Esperando la respuesta de {model}… {int(time.time() - t0)} s")
    except asyncio.CancelledError:
        pass


async def _call_ai(system: str, user: str, max_tokens: int = 2000, is_fast_task: bool = False,
                   api_keys: dict = None, skip_fallback: bool = False,
                   user_id: str = None, book_id: str = None) -> Tuple[str, str]:
    """Devuelve (texto, modelo). Lanza AIQuotaError si todo está sin cuota, AIError si no."""
    keys = _keys_of(api_keys)
    # Las fases pasan el libro en el propio dict de claves: así se ve qué modelo trabaja y cuánto tarda
    user_id = user_id or (api_keys or {}).get("_uid")
    book_id = book_id or (api_keys or {}).get("_bid")
    queue = await _get_queue(api_keys, skip_fallback)
    if not queue:
        raise AIError("No hay modelos de IA: configura una clave en Ajustes → IA.")

    waits: List[float] = []
    last_err = ""
    for m in queue:
        bk = _bk(keys, m)
        ent = _BLACKLIST.get(bk)
        if ent and ent[0] > time.time() and not skip_fallback:
            if ent[2] == "quota":
                waits.append(ent[0] - time.time())
            continue
        _ui_log(user_id, book_id, m["id"], f"Enviando la consulta a {m['id']}…")
        beat = asyncio.create_task(_heartbeat(user_id, book_id, m["id"])) if (user_id and book_id) else None
        t0 = time.time()
        try:
            print(f"[IA] Utilizando {m['provider']}/{m['id']}")
            text = await _complete(m, keys[m["provider"]], system, user, max_tokens)
            _ui_log(user_id, book_id, m["id"], f"{m['id']} respondió en {int(time.time() - t0)} s")
            try:
                from app.workers.queue_manager import cuota_limpiar
                cuota_limpiar(user_id)
            except Exception:
                pass
            print(f"[IA] {m['id']} respondió en {int(time.time() - t0)} s ({len(text)} caracteres)")
            return text, m["id"]
        except Exception as e:
            err = str(e).lower()
            status = getattr(e, "status_code", None)
            last_err = f"{m['id']}: {str(e)[:200]}"
            print(f"[IA] Fallo en {m['id']}: {err[:300]}")
            if status == 429 or any(x in err for x in ("quota", "rate limit", "resource_exhausted", "resource exhausted")):
                secs, daily = _quota_wait(err, m["provider"])
                _ui_log(user_id, book_id, m["id"], f"{m['id']} sin cuota; se prueba otro modelo…")
                _BLACKLIST[bk] = (time.time() + secs, "cuota", "quota")
                waits.append(secs)
                try:
                    from app.workers.queue_manager import cuota_publicar
                    cuota_publicar(user_id, time.time() + min(waits))
                except Exception:
                    pass
            elif status == 413 or any(x in err for x in ("too large", "context length", "maximum context", "reduce the length")):
                continue  # este modelo no admite el tamaño: probar otro, sin bloquearlo
            elif status == 404 or any(x in err for x in ("not found", "decommissioned", "deprecated")):
                _BLACKLIST[bk] = (time.time() + 3600, "no disponible", "dead")
            elif status in (401, 403) or "api key" in err:
                _BLACKLIST[bk] = (time.time() + 600, "clave rechazada", "dead")
            else:
                _ui_log(user_id, book_id, m["id"], f"{m['id']} falló; se prueba otro modelo…")
                await asyncio.sleep(2)
        finally:
            if beat:
                beat.cancel()

    if waits:
        wait = int(min(waits)) + 5
        from app.core.timeutil import hora_local
        hora = hora_local(time.time() + wait)
        raise AIQuotaError(f"Sin IA disponible: cuota agotada en todos los modelos. Reintento a las {hora}", wait)
    raise AIError(f"La IA no pudo responder ({last_err or 'sin detalle'})")


async def _call_ai_with_retry(system, user, max_tokens=2000, max_retries=3, is_fast_task=False,
                              api_keys=None, user_id=None, book_id=None):
    for i in range(max_retries):
        try:
            return await _call_ai(system, user, max_tokens, is_fast_task, api_keys, user_id=user_id, book_id=book_id)
        except AIQuotaError:
            raise  # esperar al reinicio de cuota lo decide la tarea, no un bucle corto
        except Exception:
            if i == max_retries - 1:
                raise
            await asyncio.sleep(2 * (i + 1))


def _parse_json(text: str):
    if not text:
        return None
    clean = re.sub(r"```(?:json)?\s*|```\s*", "", text).strip()
    try:
        return json.loads(clean)
    except Exception:
        match = re.search(r'\[[\s\S]*\]|\{[\s\S]*\}', clean)
        if match:
            try:
                return json.loads(match.group())
            except Exception:
                pass
    return None


# ── Ajuste del tamaño del texto al contexto ──────────────────────────────────

async def _fit(text: str, limit: int, api_keys=None, user_id=None, book_id=None) -> str:
    """Si el texto no cabe, lo condensa por trozos (sin perder nombres ni hechos)."""
    text = (text or "").strip()
    rounds = 0
    while len(text) > limit and rounds < 3:
        rounds += 1
        pieces = _split_text(text, int(limit * 0.8))
        per = max(1500, int(limit * 0.9 / len(pieces)))
        out = []
        for p in pieces:
            if len(p) <= per:
                out.append(p)
                continue
            res, _m = await _call_ai_with_retry(
                "Condensas textos literarios sin perder información clave. Responde solo con el texto condensado, en español.",
                f"Condensa el texto en unas {per // 6} palabras máximo, conservando nombres propios, hechos, "
                f"orden cronológico, relaciones y giros:\n\n{p}",
                max_tokens=per // 3 + 200, api_keys=api_keys, user_id=user_id, book_id=book_id)
            out.append(res.strip())
        text = "\n\n".join(out)
    return text[:limit]


def _norm_summary(obj) -> Optional[dict]:
    """Resumen válido = dict con 'summary' de más de 50 caracteres."""
    if isinstance(obj, list) and obj and isinstance(obj[0], dict):
        obj = obj[0]
    if not isinstance(obj, dict):
        return None
    summ = obj.get("summary")
    if isinstance(summ, (list, tuple)):
        summ = "\n".join(str(s) for s in summ)
    if not isinstance(summ, str) or len(summ.strip()) <= 50:
        return None
    events = obj.get("key_events") or []
    if not isinstance(events, list):
        events = [str(events)]
    return {"summary": summ.strip(), "key_events": [str(e) for e in events if e]}


# ── Funciones de alto nivel ──────────────────────────────────────────────────

_SUMMARY_SYSTEM = """Eres un lector atento que escribe el RESUMEN NARRATIVO de un capítulo para que, al releerlo meses después, el lector RECUERDE lo que leyó.
Cuenta QUÉ OCURRE, en orden cronológico y en presente: quién aparece, dónde y cuándo sucede cada escena, qué hace y dice cada personaje, qué se descubre o se decide, y cómo termina el capítulo (el giro o el gancho con el que cierra). Usa nombres propios y datos concretos del texto (lugares, objetos, cifras, parentescos).
REGLAS:
- El resumen es narración de hechos, NO un comentario: prohibido valorar, interpretar simbolismos, describir el tono o la atmósfera, o hablar de «el autor» y «la obra». No empieces con «En este capítulo…» ni «El capítulo explora…»: empieza directamente por los hechos.
- Usa SOLO lo que aparece en el texto; no inventes ni supongas. Si el texto es muy breve o es una portada, un epígrafe o la página de una parte, dilo en una frase y no rellenes.
- Longitud según el capítulo: unas 80-150 palabras si es corto; 150-300 si es medio; hasta 400 si es largo y denso. Varios párrafos cortos si hay varias escenas.
- Termina SIEMPRE con un último párrafo corto que empiece por «Apunte:» con un ligero análisis del capítulo en 2 o 3 frases (qué cambia, qué pista conviene recordar, qué tema o personaje gana peso). Nunca más que eso: el resumen va antes y manda.
Responde ESTRICTAMENTE con un JSON con las claves 'summary' (el resumen narrativo) y 'key_events' (lista de 3 a 8 hechos concretos, una frase cada uno, en orden). Escribe en español."""


async def _summarize_piece(label, text, book, author, api_keys, user_id, book_id):
    user = f"Capítulo: '{label}' del libro '{book}' de {author}.\n\nTexto del capítulo (resúmelo contando lo que ocurre):\n{text}"
    for _ in range(2):
        raw, m = await _call_ai_with_retry(_SUMMARY_SYSTEM, user, 3000, api_keys=api_keys, user_id=user_id, book_id=book_id)
        res = _norm_summary(_parse_json(raw))
        if res:
            return res, m
        # Prosa sin JSON: sirve como resumen si es sustancioso y no es un JSON truncado
        if raw and len(raw.strip()) > 300 and not raw.strip().startswith(("{", "[", "```")):
            return {"summary": raw.strip(), "key_events": []}, m
    raise AIError(f"La IA no devolvió un resumen válido de «{label}»")


async def summarize_chapter(title, text, book, author, api_keys=None, user_id=None, book_id=None) -> Tuple[dict, str]:
    """Resume un capítulo. Si no cabe en el contexto del modelo, lo resume por trozos y los funde."""
    chunk = int(max(8000, min(await _budget(api_keys) * 0.7, 60000)))
    body = _compress_text(text, 600_000)
    pieces = _split_text(body, chunk)
    if len(pieces) <= 1:
        return await _summarize_piece(title, body, book, author, api_keys, user_id, book_id)

    partials, model = [], ""
    for i, p in enumerate(pieces, 1):
        res, model = await _summarize_piece(f"{title} (parte {i}/{len(pieces)})", p, book, author, api_keys, user_id, book_id)
        partials.append(res)
    merged = "\n\n".join(f"[Parte {i}]\n{r['summary']}\nEventos: " + "; ".join(r["key_events"]) for i, r in enumerate(partials, 1))
    user = (f"Capítulo '{title}' de '{book}' de {author}, analizado por partes. Fúndelas en UN solo resumen narrativo "
            f"coherente del capítulo completo, contando lo que ocurre en orden cronológico (sin repetir ni comentar):\n\n{merged}")
    raw, m = await _call_ai_with_retry(_SUMMARY_SYSTEM, user, 3500, api_keys=api_keys, user_id=user_id, book_id=book_id)
    res = _norm_summary(_parse_json(raw))
    if not res:
        res = {"summary": "\n\n".join(r["summary"] for r in partials),
               "key_events": [e for r in partials for e in r["key_events"]]}
    return res, m


async def batch_limits(api_keys=None) -> Tuple[int, int]:
    """(caracteres por llamada, capítulos por llamada) según el modelo que toca."""
    budget = await _budget(api_keys)
    return int(min(budget * 0.5, 60000)), (8 if budget > 60000 else 3)


async def summarize_chapters_batch(items: list, book, author, api_keys=None, user_id=None, book_id=None):
    """
    Resume varios capítulos cortos en UNA llamada. `items` = [(título, texto), …].
    Devuelve ({posición: resumen}, modelo). Las posiciones ausentes deben reintentarse una a una.
    """
    parts = [f"### CAPÍTULO {i}: {t}\n{_compress_text(x, 12000)}" for i, (t, x) in enumerate(items, 1)]
    system = (_SUMMARY_SYSTEM.split("Responde ESTRICTAMENTE")[0] +
              "\nRecibirás varios capítulos numerados; resume cada uno por separado. Responde ESTRICTAMENTE con un ARRAY JSON con un objeto por capítulo: "
              '[{"n": 1, "summary": "...", "key_events": ["..."]}, …]. Escribe en español.')
    user = f"Libro '{book}' de {author}.\n\n" + "\n\n".join(parts)
    raw, m = await _call_ai_with_retry(system, user, min(1500 * len(items), 9000),
                                       api_keys=api_keys, user_id=user_id, book_id=book_id)
    data = _parse_json(raw)
    out = {}
    if isinstance(data, list):
        for pos, obj in enumerate(data, 1):
            if not isinstance(obj, dict):
                continue
            try:
                n = int(obj.get("n", pos))
            except (TypeError, ValueError):
                n = pos
            res = _norm_summary(obj)
            if res and 1 <= n <= len(items):
                out[n] = res
    return out, m


async def get_character_list(all_summaries, api_keys=None, user_id=None, book_id=None) -> Tuple[list, str]:
    if not all_summaries:
        return [], "Error"
    system = ('Experto literario. Identifica TODOS los personajes relevantes (nombre completo más usado, sin duplicados). '
              'Responde SOLO un array JSON: [{"name": "...", "is_main": true}]')
    budget = await _budget(api_keys)
    found, model = {}, ""
    for piece in _split_text(all_summaries, int(min(budget * 0.8, 100_000))):
        raw, model = await _call_ai_with_retry(system, f"Lista los personajes de este libro:\n{piece}", 1500,
                                               api_keys=api_keys, user_id=user_id, book_id=book_id)
        data = _parse_json(raw)
        for c in (data if isinstance(data, list) else []):
            if isinstance(c, dict) and str(c.get("name", "")).strip():
                name = str(c["name"]).strip()
                cur = found.setdefault(name.lower(), {"name": name, "is_main": False})
                cur["is_main"] = cur["is_main"] or bool(c.get("is_main"))
    low = all_summaries.lower()

    def mentions(c):
        n = c["name"].lower()
        return low.count(n) or low.count(n.split()[0])

    char_list = sorted(found.values(), key=lambda c: (not c["is_main"], -mentions(c)))
    print(f"[AI] Detectados {len(char_list)} personajes usando {model}")
    return char_list, model


_CHAR_KEYS = ("name", "role", "description", "personality", "arc", "relationships", "key_moments", "quotes")


async def analyze_single_character(name, is_main, all_summaries, book, api_keys=None, user_id=None, book_id=None):
    t = "PRINCIPAL" if is_main else "SECUNDARIO"
    system = f"""Actúa como un psicólogo narratológico y crítico literario. Realiza un estudio exhaustivo del personaje {t}.
Debes profundizar en:
- Personalidad, virtudes, defectos y motivaciones ocultas.
- Su arco de transformación a lo largo de la obra.
- La complejidad de sus relaciones y su papel temático.

Responde ESTRICTAMENTE en español con este esquema JSON:
{{"name":"{name}","role":"...","description":"Análisis amplio de su papel","personality":"Estudio psicológico detallado","arc":"Su evolución del inicio al fin","relationships":{{"personaje":"tipo de relación"}},"key_moments":["momento 1", "momento 2"],"quotes":["cita memorable"]}}"""
    budget = await _budget(api_keys)
    user = f"Contexto del libro '{book}' para analizar a '{name}':\n{_compress_text(all_summaries, int(min(budget * 0.8, 60000)))}"
    raw, m = await _call_ai_with_retry(system, user, 3500, api_keys=api_keys, user_id=user_id, book_id=book_id)
    data = _parse_json(raw)
    if isinstance(data, list) and data and isinstance(data[0], dict):
        data = data[0]
    if not isinstance(data, dict):
        raise AIError(f"La IA no devolvió una ficha válida de {name}")
    detail = {k: data.get(k) for k in _CHAR_KEYS if data.get(k)}
    detail["name"] = name
    return detail, m


async def generate_synopsis(title, author, summaries, api_keys=None, user_id=None, book_id=None):
    """Sinopsis de contracubierta a partir de fragmentos o resúmenes de los primeros capítulos (sin destripar el final)."""
    system = "Eres un experto literario. Escribes sinopsis de contracubierta en español, sin spoilers del final."
    budget = await _budget(api_keys)
    ctx = _compress_text(summaries, int(min(budget * 0.5, 30000)))
    user = (f"Escribe la sinopsis (250 a 350 palabras) del libro «{title}» de {author} usando SOLO estos fragmentos o resúmenes "
            f"de sus primeros capítulos. Tercera persona, presenta el planteamiento, los personajes y el tono; "
            f"no reveles el desenlace ni empieces con «Este libro». Responde solo con la sinopsis.\n\n{ctx}")
    text, m = await _call_ai_with_retry(system, user, 900, api_keys=api_keys, user_id=user_id, book_id=book_id)
    return text.strip(), m


async def generate_global_summary(summaries, book, author, api_keys=None, user_id=None, book_id=None):
    system = "Académico literario y ensayista. Escribe un ensayo magistral, profundo y estructurado en español sobre la obra completa."
    budget = await _budget(api_keys)
    ctx = await _fit(summaries, int(min(budget * 0.8, 120_000)), api_keys, user_id, book_id)
    user = f"Libro: '{book}' de {author}. Ensayo analítico basado en los resúmenes:\n{ctx}"
    return await _call_ai_with_retry(system, user, 4000, api_keys=api_keys, user_id=user_id, book_id=book_id)


async def generate_mindmap(summaries, book, api_keys=None, user_id=None, book_id=None):
    system = """Experto en análisis visual. Genera un mapa mental profundo del libro, en español.
Responde ÚNICAMENTE en formato JSON con esta estructura exacta:
{
  "center": "Título del libro",
  "branches": [
    {
      "label": "Idea Principal o Capítulo",
      "children": ["Detalle clave 1", "Detalle clave 2", "Concepto importante"]
    }
  ]
}"""
    budget = await _budget(api_keys)
    ctx = await _fit(summaries, int(min(budget * 0.8, 100_000)), api_keys, user_id, book_id)
    user = f"Contexto para el mapa mental de {book}:\n{ctx}"
    for _ in range(2):
        raw, m = await _call_ai_with_retry(system, user, 4000, api_keys=api_keys, user_id=user_id, book_id=book_id)
        data = _parse_json(raw)
        if isinstance(data, dict) and isinstance(data.get("branches"), list) and data["branches"]:
            data.setdefault("center", book)
            return data, m
    raise AIError("La IA no devolvió un mapa mental válido")


async def generate_podcast_script(title, author, summary, chars, api_keys=None, user_id=None, book_id=None):
    system = "Guionista de podcast en español. ANA y CARLOS dialogan. Formato ANA: ... / CARLOS: ..."
    budget = await _budget(api_keys)
    names = ", ".join(c.get("name", "") for c in (chars or []) if c.get("name"))
    user = (f"Podcast sobre «{title}» de {author}. Personajes: {names}\n"
            f"Contexto:\n{_compress_text(summary, int(min(budget * 0.6, 20000)))}")
    return await _call_ai_with_retry(system, user, 6000, api_keys=api_keys, user_id=user_id, book_id=book_id)


async def talk_to_book(title, author, context, msg, mode="default", history=None, api_keys=None):
    system = (f"Experto en {title}. Contexto:\n{_compress_text(context, 20000)}\n\n"
              "Cuando respondas con datos del libro, apóyate en los FRAGMENTOS DEL TEXTO si los hay y cita entre comillas el pasaje y el capítulo "
              "(p. ej. «…» — Capítulo 12). Si el contexto no lo recoge, dilo; no inventes citas. Respeta el LÍMITE DE LECTURA si existe.")
    return await _call_ai_with_retry(system, f"Usuario: {msg}", 2000, api_keys=api_keys)


async def test_api_key(provider, key, model=None):
    """Prueba una clave: listar los modelos ya la valida (no gasta cuota)."""
    ks = {"gemini": "", "groq": "", "openai": "", "preferred_model": model}
    ks[provider] = key
    for bk in [k for k in _BLACKLIST if k.startswith(hashlib.sha256(key.encode()).hexdigest()[:8])]:
        del _BLACKLIST[bk]
    print(f"[IA] Probando API de {provider}...")
    try:
        models = await _discover_provider(provider, _ck(key))
    except Exception as e:
        print(f"[IA] Test fallido en {provider}: {e}")
        raise
    if not models:
        raise AIError(f"{provider}: la clave es válida pero no ofrece modelos de texto utilizables")
    print(f"[IA] API Key de {provider} válida. Modelos: {len(models)}.")
    return True


async def generar_apuntes(items: list, book, author, api_keys=None, user_id=None, book_id=None):
    """
    Escribe el «Apunte» (análisis ligero de 2-3 frases) de varios capítulos A PARTIR DE SU RESUMEN, sin volver a leer el capítulo.
    `items` = [(título, resumen, hechos_clave)]. Devuelve ({posición: texto}, modelo).
    """
    partes = []
    for i, (t, res, ev) in enumerate(items, 1):
        hechos = "; ".join(str(e) for e in (ev or [])[:8])
        partes.append(f"### CAPÍTULO {i}: {t}\nResumen: {_compress_text(res, 3500)}" + (f"\nHechos clave: {hechos}" if hechos else ""))
    system = ("Eres un lector atento. De cada capítulo recibes su resumen narrativo. Escribe su «Apunte»: un análisis ligero de 2 o 3 frases "
              "(qué cambia, qué pista conviene recordar, qué tema o personaje gana peso). Usa SOLO lo que dice el resumen: no inventes hechos ni "
              "repitas el resumen. Escribe en español. Responde ESTRICTAMENTE con un ARRAY JSON: "
              '[{"n": 1, "apunte": "..."}, …] con un objeto por capítulo.')
    user = f"Libro '{book}' de {author}.\n\n" + "\n\n".join(partes)
    raw, m = await _call_ai_with_retry(system, user, min(260 * len(items) + 200, 4000),
                                       api_keys=api_keys, user_id=user_id, book_id=book_id)
    data = _parse_json(raw)
    out = {}
    if isinstance(data, list):
        for pos, obj in enumerate(data, 1):
            if not isinstance(obj, dict):
                continue
            try:
                n = int(obj.get("n", pos))
            except (TypeError, ValueError):
                n = pos
            txt = str(obj.get("apunte") or "").strip()
            txt = re.sub(r"^\s*apunte\s*:\s*", "", txt, flags=re.I)
            if 1 <= n <= len(items) and len(txt) > 20:
                out[n] = txt
    return out, m
