import os; os.environ["NODESC"]="1"
from simulador import *
fresh(); qm.enqueue(UID, "b1", "Los Huérfanos", ["1","2","3","4","5","6"]); drain()
b,_,_=report("t7"); print("sinopsis:", (b.synopsis or "")[:60])
