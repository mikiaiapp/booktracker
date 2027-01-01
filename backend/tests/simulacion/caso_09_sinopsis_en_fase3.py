import os; os.environ["NODESC"]="1"
from simulador import *
import app.services.book_web as bw
async def web_no(title, author=None): return {}
bw.search_web_sources = web_no
fresh()
# libro ya «identificado» como en el caso real: fase 1 hecha sin sinopsis
async def pre():
    async for db in dbm.get_user_db(UID):
        b=(await db.execute(select(Book).where(Book.id=="b1"))).scalar_one(); b.phase1_done=True; b.author="Carmen Mola"; await db.commit()
import simulador; simulador.loop.run_until_complete(pre())
qm.enqueue(UID, "b1", "Los Huérfanos", ["2","3","4","5","6"]); drain()
b,_,_=report("t9")
order=[s[:22] for _,s in CALLS]
i_syn=next(i for i,x in enumerate(order) if x.startswith("Eres un experto liter")); i_cap=next(i for i,x in enumerate(order) if "crítico literario" in x or "capítulos numerados" in x or "Actúa como un experto crítico" in x or x.startswith("Actúa"))
print("sinopsis antes del primer resumen de capítulo:", i_syn < i_cap, "| primeras llamadas:", order[:3])
