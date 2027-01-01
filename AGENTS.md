# BookTracker — guía para asistentes de IA y mantenedores

**Lee primero** [`docs/FUNCIONAMIENTO.md`](docs/FUNCIONAMIENTO.md) (qué hace la app y cómo) y [`docs/DESARROLLO.md`](docs/DESARROLLO.md) (cómo probar, desplegar y qué documentar).

## Reglas de trabajo
- Puedes ejecutar comandos y scripts sin pedir confirmación, salvo que la acción sea destructiva (borrar datos o ficheros, `push --force`) o afecte a secretos.
- **Antes de dar un cambio por bueno:** `python -m compileall backend/app`, compilar el frontend y `python backend/tests/simulacion/ejecutar.py` si tocaste el análisis.
- **Documenta en el mismo cambio:** `docs/FUNCIONAMIENTO.md`, manual, `CHANGELOG.md`, `STRUCTURE.md` y README según corresponda (tabla en `docs/DESARROLLO.md`).
- Nunca subas `.env`, claves ni datos de usuarios. Los commits no deben contener secretos.
- Idioma de la interfaz y de la documentación: **castellano**.
