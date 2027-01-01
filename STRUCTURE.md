# 📁 Estructura del proyecto

> Al día con la v2.11 (1/1/2027). Cómo funciona cada pieza: [`docs/FUNCIONAMIENTO.md`](docs/FUNCIONAMIENTO.md).

```
booktracker/
├── README.md · QUICKSTART.md · CHANGELOG.md
├── Manual_Usuario_BookTracker.md · Manual_Usuario.html   # manual de usuario (Markdown e imprimible)
├── docs/
│   ├── FUNCIONAMIENTO.md        # referencia completa (fuente única)
│   ├── DESARROLLO.md            # cómo probar, desplegar y qué documentar
│   ├── images/ · demo/          # capturas y demo animada del README
├── docker-compose.yml           # stack: nginx, ui, api, worker, redis, db-init
├── docker-compose.local.yml     # versión para PC (Windows)
├── BOOKTRACKER.bat · setup.sh   # arranque en Windows / preparación en NAS
├── nginx/nginx.conf             # puerta de entrada y límites de subida
│
├── AGENTS.md                    # guía para asistentes de IA y mantenedores
├── backend/                     # FastAPI + Celery (Python 3.12)
│   ├── tests/simulacion/        # banco de pruebas del análisis (Redis falso, IA simulada): python ejecutar.py
│   └── app/
│       ├── main.py              # arranque y rutas
│       ├── api/
│       │   ├── auth.py          # registro, verificación, login, 2FA, recuperación
│       │   ├── passkeys.py      # claves de acceso (Face ID / huella, WebAuthn)
│       │   ├── users.py         # perfil, ajustes de IA, modelos, atajo del iPhone
│       │   ├── books.py         # subida (web y atajo), ficha, portada, descarga
│       │   ├── analysis.py      # fases, cola, audio (podcast y lecturas), autores
│       │   ├── chat.py          # diálogo con el libro
│       │   └── social.py        # amigos y libros compartidos
│       ├── core/                # config, cifrado, bases de datos, correo, seguridad
│       ├── models/              # user, book (Book/Chapter/Character/…), friendship, passkey
│       ├── services/
│       │   ├── ai_analyzer.py   # capa de IA: modelo de Ajustes, cuota, lotes, condensado
│       │   ├── book_identifier.py  # fase 1: datos del archivo, bibliotecas, carátula, biografía
│       │   ├── book_web.py      # tiendas online (Amazon.es, TodosTusLibros)
│       │   ├── book_parser.py   # capítulos de PDF y EPUB según su índice
│       │   └── tts_service.py   # voz (OpenAI tts-1) y podcast
│       └── workers/
│           ├── celery_app.py    # Celery y retoma al arrancar
│           ├── queue_manager.py # cola por usuario, progreso y contadores (Redis)
│           └── tasks.py         # fases 1-7 y tareas de mantenimiento
│
└── frontend/                    # React + Vite
    ├── index.html               # estilos maestros
    └── src/
        ├── App.jsx · main.jsx
        ├── pages/               # Library, Upload, Book, Authors, Friends, Settings (+Profile y APISettings), Login, Register
        ├── components/          # Layout, PhaseDots, LiteraryDialogue, MindMap, CharacterNetwork, InteractiveTimeline, PasskeysCard, ShortcutCard, CoverPicker, BookCover
        ├── store/authStore.js
        └── utils/               # api.js (cliente), passkeys.js
```

Carpetas sueltas de mantenimiento: `scripts/` y `scratch/` (limpiezas puntuales de la base), `test_logic.py`.
