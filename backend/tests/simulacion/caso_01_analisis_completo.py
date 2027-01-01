from simulador import *
p = f"{BASE}/uploads/b.epub"; make_epub(p)
loop = asyncio.new_event_loop(); asyncio.set_event_loop(loop)
loop.run_until_complete(setup(p))
print("== Caso 1: análisis completo, modelo de Ajustes obsoleto (gemini-1.5-flash) ==")
qm.enqueue(UID, "b1", "Los Huérfanos", ["1","2","3","4","5","6"])
print("tareas ejecutadas:", drain())
b, chs, chars = report("caso1")
used = {}
for m, _ in CALLS: used[m] = used.get(m, 0) + 1
print("llamadas por modelo:", used, "total", len(CALLS))
print("cola tras terminar:", qm.get_state(UID)["active"], qm.get_state(UID)["queue"])
