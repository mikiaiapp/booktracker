from simulador import *
print("== Caso 2: el capítulo 3 nunca se puede resumir ==")
fresh(); MODE["fail_chapter"] = "caso 3,"
qm.enqueue(UID, "b1", "Los Huérfanos", ["1","2","3","4","5","6"]); print("tareas:", drain())
report("caso2"); print("llamadas:", len(CALLS))
