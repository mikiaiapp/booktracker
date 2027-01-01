"""Ejecuta todas las simulaciones y comprueba el resultado esperado de cada una.

    cd backend/tests/simulacion && python3 ejecutar.py

Necesita: fakeredis, celery, sqlalchemy[asyncio], aiosqlite, pydantic-settings, ebooklib, beautifulsoup4,
pymupdf, httpx, openai, pillow, cryptography, python-jose, passlib (ver requirements.txt + fakeredis).
No usa red, ni Redis real, ni claves, ni datos reales.
"""
import os
import subprocess
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))

# fichero -> textos que deben aparecer en la salida
ESPERADO = {
    "caso_01_analisis_completo.py": ["status=complete", "fases=[True, True, True, True, True, True]"],
    "caso_02_capitulo_imposible.py": ["status=complete", "'error': 1", "no se pudieron resumir"],
    "caso_03_cuota_agotada.py": ["Reintentando phase3", "status=complete"],
    "caso_04_reinicio_del_worker.py": ["recuperadas: 1", "[despues] status=complete", "llama-3.3-70b-versatile"],
    "caso_05_mensajes_de_progreso.py": ["status=complete", "F1", "F3"],
    "caso_06_autor_en_fase_7.py": ["status=complete"],
    "caso_07_sin_descripcion.py": ["status=complete"],
    "caso_08_tiendas_online.py": ["web-ok] status=complete", "llamadas IA de sinopsis: 0", "web-no] status=complete"],
    "caso_09_sinopsis_en_fase3.py": ["sinopsis antes del primer resumen de capítulo: True"],
    "caso_10_no_pasa_de_fase.py": ["[A] status=error", "capítulos creados: 0", "['F1', 'F2', 'F3', 'F4', 'F5', 'F6', 'F7']"],
}

fallos = 0
for fichero, textos in ESPERADO.items():
    r = subprocess.run([sys.executable, "-W", "ignore", fichero], cwd=AQUI, capture_output=True, text=True, timeout=600)
    salida = r.stdout + r.stderr
    faltan = [t for t in textos if t not in salida]
    if faltan:
        fallos += 1
        print(f"FALLO  {fichero}: falta {faltan}")
        print("\n".join(salida.strip().splitlines()[-8:]))
    else:
        print(f"OK     {fichero}")
print("\n" + ("TODO CORRECTO" if not fallos else f"{fallos} simulación(es) con fallos"))
sys.exit(1 if fallos else 0)
