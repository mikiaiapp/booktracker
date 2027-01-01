import os; os.environ["NODESC"]="1"
from simulador import *
import app.services.book_web as bw
async def web_no(title, author=None): return {}
bw.search_web_sources = web_no
print("== A: sinopsis imposible (la IA falla al redactarla): NO debe pasar de la fase 1 ==")
fresh()
_orig = fake_complete
async def boom(m, token, system, user, max_tokens):
    if "SOLO estos" in user: raise RuntimeError("500 error interno del modelo")
    return await _orig(m, token, system, user, max_tokens)
ai._complete = boom
qm.enqueue(UID, "b1", "Los Huérfanos", ["1","2","3","4","5","6"]); drain()
b,chs,_=report("A"); print("capítulos creados:", len(chs), "| llamadas de resumen de capítulos:", sum(1 for _,s in CALLS if "crítico" in s or "Actúa" in s))
print("== B: flujo normal: fase 1 con sinopsis, y fase 7 (autor) al final, visible ==")
ai._complete = _orig; LOG.clear()
fresh(); 
async def bio(*a, **k): return "Biografía larga " * 20
bi.get_author_bio_rich = bio
qm.enqueue(UID, "b1", "Los Huérfanos", ["1","2","3","4","5","6"]); print("tareas:", drain())
b,_,_=report("B"); print("autor:", len(b.author_bio or ""), "chars bio |", b.author_bibliography)
fases=[]
for m,d,mo in LOG:
    ph=(m or "")[:2]
    if ph.startswith("F") and (not fases or fases[-1]!=ph): fases.append(ph)
print("orden de fases vistas:", fases)
