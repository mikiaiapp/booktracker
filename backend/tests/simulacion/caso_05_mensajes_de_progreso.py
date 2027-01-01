from simulador import *
fresh(); qm.enqueue(UID, "b1", "Los Huérfanos", ["1","2","3","4","5","6"]); drain()
seen=[]
for m,d,mo in LOG:
    k=(m,d)
    if k not in seen: seen.append(k)
for m,d in seen[:18]: print(f"{m!s:55.55} | {d}")
print("...", len(seen), "estados distintos"); report("t5")
