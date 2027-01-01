# BookTracker — Guía de desarrollo y mantenimiento

> Para quien mantenga el código (persona o asistente de IA). Qué hace la app: [`FUNCIONAMIENTO.md`](FUNCIONAMIENTO.md). Uso: [`../Manual_Usuario_BookTracker.md`](../Manual_Usuario_BookTracker.md).

## 1. Ejecutar en local
- **Todo el stack:** `docker compose -f docker-compose.local.yml up --build` (PC) o `docker-compose.yml` (servidor). Define `SECRET_KEY` (obligatoria) y, si quieres correo, `SMTP_*`.
- **Backend suelto:** `cd backend && pip install -r requirements.txt && uvicorn app.main:app --reload`; el worker: `celery -A app.workers.celery_app worker --loglevel=info --concurrency=1`. Hace falta un Redis.
- **Frontend suelto:** `cd frontend && npm install && npm run dev`.

## 2. Comprobaciones antes de subir un cambio
1. **Sintaxis del backend:** `python -m compileall backend/app`.
2. **Frontend:** compilar (`npm run build`) o, sin Node completo, `esbuild <fichero.jsx> --loader:.jsx=jsx` y un empaquetado de prueba (`esbuild src/main.jsx --bundle --packages=external --loader:.css=empty`). Un `eslint` con solo `no-undef` detecta identificadores que faltan.
3. **Bibliografía**: `cd backend && python -m unittest tests.test_biblio_dedupe`.
4. **Voz (TTS)**: `cd backend && python -m unittest tests.test_tts` (motores, Gemini simulado, PCM→MP3; necesita `lameenc`).
5. **Simulación del análisis** (sin red, sin Redis real, sin claves): `cd backend/tests/simulacion && python ejecutar.py`. Recorre diez casos: análisis completo, capítulo imposible, cuota agotada, reinicio del worker, progreso, autor (fase 7), libro sin descripción, tiendas online, sinopsis en la fase 3 y «no se pasa de fase». Los requisitos están en la cabecera de `ejecutar.py`.
6. Si cambias una fase, su criterio de «completa» o la cola, **añade o ajusta una simulación**.

## 3. Reglas del código
- **Las fases solo se dan por hechas con datos reales** (`_finalize_book_status` en `workers/tasks.py`). No se añaden banderas nuevas sin criterio; no se avanza de fase sin terminar la anterior.
- **IA:** siempre con `_call_ai` (`services/ai_analyzer.py`), que respeta el modelo de Ajustes del usuario; no poner nombres de modelos fijos (salvo el último recurso del catálogo). Hay que distinguir `AIQuotaError` (esperar y reintentar) de `AIError` (fallo visible).
- **Nada de bucles sin tope:** todo reintento tiene contador (`queue_manager.bump`) o número máximo.
- **Progreso visible:** cada paso largo debe llamar a `update_progress(...)` con un `detail` claro.
- **Secretos:** las claves de IA de los usuarios van cifradas (`core/crypto.py`); nunca se escriben en registros ni se devuelven completas. No subir `.env` ni claves.
- **Tiendas online:** una consulta por análisis, con cabeceras de navegador y tolerancia a 403/503 (`services/book_web.py`).

## 4. Despliegue
- El stack se reconstruye desde el repositorio (`pull_policy: build`); cambiar `CACHE_BUST` en el compose (`vX.Y.Z`) fuerza la reconstrucción de las imágenes y evita que el móvil use la web en caché.
- **Redesplegar reinicia el worker**, pero la cola está en disco y los análisis en curso **se retoman solos**.
- Tras desplegar, comprobar que cambió de verdad (p. ej. una ruta nueva pasa de 404 a 401 sin sesión).

## 5. Documentación: qué hay que tocar con cada cambio
| Si cambia… | Actualizar |
|---|---|
| Cómo funciona algo | `docs/FUNCIONAMIENTO.md` |
| Lo que ve o hace el usuario | `Manual_Usuario_BookTracker.md` y `Manual_Usuario.html` |
| Instalación o variables | `README.md` y `QUICKSTART.md` |
| Cualquier versión | `CHANGELOG.md` |
| Archivos o carpetas | `STRUCTURE.md` |

Los documentos `ESTADO_*`, `MEJORAS_UX_*`, `EXECUTIVE_SUMMARY`, `CHECKLIST`, `MIGRATION` y `FIX_PORTADAS_AUTORES` son históricos.
