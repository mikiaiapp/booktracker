from simulador import *
print("== Caso 3: cuota agotada en todos los modelos durante la fase 3 ==")
fresh(); 
qm.enqueue(UID, "b1", "Los Huérfanos", ["1","2","3","4","5","6"])
# se deja correr fases 1-2 y se activa la cuota justo antes de la 3
while PENDING and PENDING[0][0].name != "process_book_phase3": drain(1)
MODE["quota_calls"] = 2
print("tareas:", drain()); report("caso3"); print("llamadas:", len(CALLS))
