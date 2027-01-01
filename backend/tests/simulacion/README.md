# Simulaciones del análisis

Banco de pruebas de extremo a extremo del worker: EPUB de prueba generado al vuelo, **Redis falso** (`fakeredis`), **IA simulada** y SQLite temporal. No usa red, claves ni datos reales.

    cd backend/tests/simulacion
    python ejecutar.py

`simulador.py` monta el entorno (`fresh()` crea un libro nuevo, `drain()` ejecuta las tareas encoladas, `report()` imprime el estado). Cada `caso_NN_*.py` prepara un escenario; `ejecutar.py` comprueba que la salida contiene lo esperado. Requisitos en la cabecera de `ejecutar.py`.
