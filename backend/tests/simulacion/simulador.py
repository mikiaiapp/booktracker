"""Simulación de extremo a extremo: EPUB real de prueba, Redis falso, IA simulada. No toca red ni datos reales."""
import os, sys, json, re, asyncio, shutil, warnings
warnings.filterwarnings("ignore")
SP = os.path.dirname(os.path.abspath(__file__))
import tempfile
BASE = os.path.join(tempfile.gettempdir(), "booktracker_simulacion"); shutil.rmtree(BASE, ignore_errors=True)
for d in ("databases", "uploads", "audio", "covers"): os.makedirs(f"{BASE}/{d}")
os.environ.update(SECRET_KEY="test-secret-123456789012345678901234", DATABASE_DIR=f"{BASE}/databases", UPLOADS_DIR=f"{BASE}/uploads",
                  AUDIO_DIR=f"{BASE}/audio", COVERS_DIR=f"{BASE}/covers", REDIS_URL="redis://fake/0")
sys.path.insert(0, os.path.abspath(os.path.join(SP, "..", "..")))

import fakeredis, redis
_server = fakeredis.FakeServer()
redis.from_url = lambda *a, **k: fakeredis.FakeStrictRedis(server=_server, decode_responses=True)

from ebooklib import epub
def make_epub(path, n=8):
    b = epub.EpubBook(); b.set_identifier("9788401234567"); b.set_title("Los Huérfanos"); b.set_language("es"); b.add_author("Carmen Mola")
    if not os.environ.get("NODESC"): b.add_metadata("DC", "description", "<p>" + "Una novela de intriga con una investigación policial. " * 8 + "</p>")
    items = []
    for i in range(1, n + 1):
        c = epub.EpubHtml(title=f"Capítulo {i}", file_name=f"c{i}.xhtml", lang="es")
        c.content = f"<html><body><h1>Capítulo {i}</h1>" + "".join(f"<p>Elena Blanco y Ángel Zárate investigan el caso {i}, frase {k}.</p>" for k in range(60)) + "</body></html>"
        b.add_item(c); items.append(c)
    b.toc = [epub.Link(c.file_name, f"Capítulo {i+1}", f"c{i}") for i, c in enumerate(items)]
    b.spine = ["nav"] + items; b.add_item(epub.EpubNcx()); b.add_item(epub.EpubNav())
    epub.write_epub(path, b)

from app.services import ai_analyzer as ai
from app.services import book_identifier as bi
import app.services.book_web as _bw
async def _sin_tiendas(*a, **k): return {}   # por defecto, sin consultar tiendas reales
_bw.search_web_sources = _sin_tiendas
CALLS = []
MODE = {"fail_chapter": None, "quota_calls": 0, "bad_json_title": None}

async def fake_discover(keys, force=False):
    return [{"provider": "gemini", "id": "gemini-2.5-flash", "score": 60, "ctx": 1_000_000},
            {"provider": "groq", "id": "llama-3.3-70b-versatile", "score": 100, "ctx": 128000}]
ai._discover = fake_discover

async def fake_complete(m, token, system, user, max_tokens):
    CALLS.append((m["id"], system[:30]))
    if MODE["quota_calls"] > 0:
        MODE["quota_calls"] -= 1
        class E(Exception): status_code = 429
        raise E("429 quota exceeded, retry in 7s")
    if "Si no conoces este libro" in user: return "DESCONOCIDO"
    if "SOLO estos" in user: return "Sinopsis generada desde el texto del libro. " * 12
    if "ARRAY JSON con un objeto por capítulo" in system:
        n = len(re.findall(r"### CAPÍTULO \d+", user))
        if MODE["fail_chapter"] and MODE["fail_chapter"] in user: return "basura sin json"
        return json.dumps([{"n": i, "summary": "Análisis largo del capítulo %d. " % i * 6, "key_events": ["a", "b"]} for i in range(1, n + 1)])
    if "crítico literario. Analiza" in system:
        if MODE["fail_chapter"] and MODE["fail_chapter"] in user: return "no json {{"
        return json.dumps({"summary": "Resumen analítico detallado de este capítulo. " * 5, "key_events": ["x", "y"]})
    if "Identifica TODOS los personajes" in system:
        return json.dumps([{"name": "Elena Blanco", "is_main": True}, {"name": "Ángel Zárate", "is_main": True}])
    if "psicólogo narratológico" in system:
        nm = re.search(r'"name":"([^"]+)"', system).group(1)
        return json.dumps({"name": nm, "role": "protagonista", "description": "d", "personality": "p", "arc": "a", "relationships": {"x": "y"}, "key_moments": ["m"], "quotes": ["q"], "basura": 1})
    if "Experto en análisis visual" in system:
        return json.dumps({"center": "Los Huérfanos", "branches": [{"label": "L", "children": ["a"]}]})
    if "Guionista" in system:
        return "ANA: hola\nCARLOS: hola\n" * 40
    if "Condensas" in system:
        return "condensado " * 50
    return "Texto largo de ensayo o sinopsis. " * 30
ai._complete = fake_complete

async def no_net(*a, **k): return {}
bi.search_open_library = no_net; bi.search_google_books = no_net
async def _wiki(*a, **k): return ""
bi._fetch_wikipedia_extract = _wiki
async def _bib(*a, **k): return []
bi.get_author_bibliography = _bib
async def _gbc(*a, **k): return None
bi._get_google_books_cover = _gbc

from app.workers import tasks, queue_manager as qm
from app.workers.celery_app import celery_app
PENDING = []
class _R:  # resultado falso de .delay
    id = "fake-task"
def _mk(t):
    def delay(*a, **k):
        PENDING.append((t, a, k)); return _R()
    return delay
for _n in ("process_book_phase1","process_book_phase2","process_book_phase3","process_book_phase4","process_book_phase5","process_book_phase6","process_book_phase7","resume_book_task","summarize_chapter_task"):
    _t = getattr(tasks, _n); _t.delay = _mk(_t)
def drain(limit=200):
    n = 0
    while PENDING and n < limit:
        t, a, k = PENDING.pop(0); n += 1
        try: t.apply(args=a, kwargs=k, throw=True)
        except Exception as e: print("  (excepción de tarea:", type(e).__name__, str(e)[:120], ")")
    return n
async def fake_tts(script, path, api_keys=None): open(path, "wb").write(b"x" * 100)
tasks.synthesize_podcast = fake_tts
async def fake_keys(uid, bid=None): return {"gemini": "k1", "groq": "k2", "preferred_model": "gemini-1.5-flash"}
tasks._get_user_api_keys = fake_keys

from app.core import database as dbm
from app.models.book import Book, Chapter, Character
from sqlalchemy import select
UID = "u1"

async def setup(epub_path):
    from app.models.base import Base
    async for db in dbm.get_user_db(UID):
        db.add(Book(id="b1", title="Los Huérfanos", file_path=epub_path, file_type="epub")); await db.commit()

async def state():
    async for db in dbm.get_user_db(UID):
        b = (await db.execute(select(Book).where(Book.id == "b1"))).scalar_one()
        chs = (await db.execute(select(Chapter).where(Chapter.book_id == "b1"))).scalars().all()
        chars = (await db.execute(select(Character).where(Character.book_id == "b1"))).scalars().all()
        return b, chs, chars

def report(tag):
    b, chs, chars = asyncio.get_event_loop().run_until_complete(state())
    st = {}
    for c in chs: st[c.summary_status] = st.get(c.summary_status, 0) + 1
    print(f"[{tag}] status={b.status} fases={[b.phase1_done,b.phase2_done,b.phase3_done,b.phase4_done,b.phase5_done,b.phase6_done]} caps={st} personajes={[c.name for c in chars]} cover={bool(b.cover_local)} sinopsis={len(b.synopsis or '')} error={b.error_msg!r}")
    return b, chs, chars

import time
def _mk_retry(t):
    def retry(exc=None, countdown=None, max_retries=None, **k):
        print(f"  (reintento programado en {countdown}s; en la simulación espero 1,5 s)")
        time.sleep(1.5)
        PENDING.insert(0, (t, tuple(t.request.args or ()), dict(t.request.kwargs or {})))
        return RuntimeError("Retry simulado")
    return retry
for _n in ("process_book_phase1","process_book_phase2","process_book_phase3","process_book_phase4","process_book_phase5","process_book_phase6"):
    _t = getattr(tasks, _n); _t.retry = _mk_retry(_t)
ai._quota_wait = lambda err, prov: (1, False)
def fresh(n=8):
    global loop
    shutil.rmtree(f"{BASE}/databases", ignore_errors=True); os.makedirs(f"{BASE}/databases")
    qm._r().flushall(); CALLS.clear(); PENDING.clear(); ai._BLACKLIST.clear()
    dbm._user_engines.clear() if hasattr(dbm, "_user_engines") else None
    p = f"{BASE}/uploads/b.epub"; make_epub(p, n)
    loop = asyncio.new_event_loop(); asyncio.set_event_loop(loop)
    loop.run_until_complete(setup(p))

# registro de mensajes para ver que hay detalle en cada paso
_orig = qm.update_progress
LOG = []
def _spy(uid, bid, phase, pct, msg="", model="", detail=None):
    _orig(uid, bid, phase, pct, msg, model=model, detail=detail)
    i = qm._r().hgetall(qm._ik(uid, bid)); LOG.append((i.get("msg"), i.get("detail"), i.get("model")))
qm.update_progress = _spy
import app.services.ai_analyzer as _a
