import os; os.environ["NODESC"]="1"
from simulador import *
import app.services.book_web as bw
async def web_ok(title, author=None):
    return {"source":"Amazon.es","isbn":"9788408324751","cover_url":None,"synopsis":"Sinopsis del editor desde tienda. "*10}
print("== con tienda que responde: fase 1 ==")
bw.search_web_sources = web_ok
fresh(); qm.enqueue(UID, "b1", "Los Huérfanos", ["1","2","3","4","5","6"]); drain()
b,_,_=report("web-ok"); print("sinopsis:", b.synopsis[:40], "| isbn", b.isbn, "| llamadas IA de sinopsis:", sum(1 for c in CALLS if "sinopsis" in c[1].lower() or "Escribes" in c[1]))
print("== con tienda bloqueada (503): respaldo IA desde texto ==")
async def web_no(title, author=None): return {}
bw.search_web_sources = web_no
fresh(); qm.enqueue(UID, "b1", "Los Huérfanos", ["1","2","3","4","5","6"]); drain()
b,_,_=report("web-no"); print("sinopsis:", b.synopsis[:40])
