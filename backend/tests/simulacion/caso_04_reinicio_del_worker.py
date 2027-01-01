from simulador import *
print("== Caso 4: el worker se reinicia a mitad del análisis + modelo llama de Ajustes ==")
fresh()
async def keys2(uid, bid=None): return {"gemini": "k1", "groq": "k2", "preferred_model": "llama-3.3-70b-versatile"}
tasks._get_user_api_keys = keys2
qm.enqueue(UID, "b1", "Los Huérfanos", ["1","2","3","4","5","6"])
while PENDING and PENDING[0][0].name != "process_book_phase3": drain(1)
print("-- worker muerto; tarea pendiente perdida:", [p[0].name for p in PENDING]); PENDING.clear()
report("antes")
print("recuperadas:", qm.recover_all()); print("tareas:", drain()); report("despues")
used = {}
for m,_ in CALLS: used[m] = used.get(m,0)+1
print("llamadas por modelo:", used)
