from simulador import *
fresh(); qm.enqueue(UID, "b1", "Los Huérfanos", ["1","2","3","4","5","6"])
n=drain(); print("tareas:", n, [p for p in []])
report("t6")
async def fake_bib(a, api_keys=None, on_step=None): return [{"title":"X"}]
bi.get_author_bibliography = fake_bib
print("la bibliografía quedó fuera de la fase 1 (sin llamadas de IA para ella):", len(CALLS))
