# BookTracker — Funcionamiento completo (referencia)

> Documento de referencia de lo que hace la aplicación **hoy** (v2.11). Se revisó contra el código el 1/1/2027.
> Es la fuente única: el README resume, el manual de usuario explica el uso y **este documento** describe el funcionamiento por dentro.
> Los demás `.md` de la raíz (`ESTADO_*`, `MEJORAS_UX_*`, `EXECUTIVE_SUMMARY`, `CHECKLIST`, `STRUCTURE`, `MIGRATION`, `FIX_PORTADAS_AUTORES`) son **históricos** y llevan un aviso.

## 1. Qué es

Biblioteca personal de libros (PDF y EPUB) que se analizan con IA: ficha, capítulos resumidos, personajes, ensayo global, mapa mental, podcast de audio y diálogo con el libro. Cada usuario usa **sus propias claves de IA**. Se instala con Docker (NAS con Portainer o PC con Docker Desktop).

## 2. Arquitectura

| Contenedor | Qué es | Notas |
|---|---|---|
| `booktracker-nginx` | Puerta de entrada (`NGINX_PORT`, 8080 por defecto) | Sirve la web, `/api/` al servidor, `/data/covers/` y `/data/audio/`; subida hasta 200 MB (270 MB en el atajo); 300 s de espera |
| `booktracker-ui` | Web React (Vite) | Páginas en §5 |
| `booktracker-api` | FastAPI (Python 3.12) | 79 rutas, §9 |
| `booktracker-worker` | Celery, **1 tarea a la vez** | Ejecuta el análisis; dentro de cada tarea hay varias llamadas a la IA en paralelo (`AI_CONCURRENCY`, 3) |
| `booktracker-redis` | Cola y estado del análisis | Con AOF en disco: la cola sobrevive a reinicios |
| `booktracker-db-init` | Prepara permisos de la carpeta de bases de datos | Arranca y termina |

**Datos** (carpeta del host `/volume1/docker/booktracker/data`): `databases/` (SQLite), `uploads/` (libros originales), `covers/`, `audio/` (podcast y lecturas en caché), `redis/`.

**Variables del stack**: `SECRET_KEY` (obligatoria; cifra las claves de IA y firma las sesiones), `APP_URL`, `NGINX_PORT`, correo (`SMTP_*` o `CENTRAL_EMAIL_*`), `AI_CONCURRENCY`, `WEBAUTHN_RP_ID`/`WEBAUTHN_ORIGIN` (opcionales; por defecto salen de `APP_URL`, solo https o localhost).

**Bases de datos** (SQLite): `global.db` (usuarios, amistades, claves de acceso) y una por usuario, `{id}.db`, con `books`, `book_parts`, `chapters`, `characters`, `analysis_jobs`, `chat_messages`.

## 3. Usuarios y seguridad

- **Registro** con verificación del correo por enlace; **recuperación** de contraseña por enlace (1 h). Correo por SMTP o por un servicio central.
- **2FA** solo con app autenticadora (TOTP). **Claves de acceso (Face ID / huella / PIN, WebAuthn)**: entrar sin contraseña ni código; se activan en *Ajustes → Cuenta y seguridad* o desde la pantalla del código.
- **Claves de IA** (Gemini, Groq, OpenAI) por usuario, **cifradas** en la base; nunca se devuelven completas. Los audios usan la clave de Gemini (voces gratuitas dentro de los límites de Google) o la de OpenAI (`tts-1`, de pago), según la voz elegida; en un libro compartido, si quien escucha no tiene la suya, se usa la del propietario.
- **Atajo del iPhone**: clave personal (`shortcut-token`) para subir un PDF/EPUB compartiéndolo desde cualquier app; el servidor responde siempre con un `mensaje` que el atajo muestra.
- Sesión: JWT de 24 h.

## 4. Biblioteca y subida de libros

- **Subir**: un archivo o **varios a la vez**, arrastrando; solo PDF y EPUB. También con el **atajo** y creando una **ficha sin archivo** (solo metadatos; el archivo se adjunta luego).
- Al subir, el libro queda «en cola» y entra en el análisis (§6). **Duplicados:** se guarda el SHA-256 del archivo (`Book.file_hash`); si ya tienes ese archivo —o un libro con el mismo título normalizado— el servidor responde 409 con «Ya tienes «X»…» y no gasta cuota; la pantalla de subida pregunta si quieres subirlo igualmente (`?force=true`). En la subida en lote el duplicado sale como error de esa fila.
- **Rehacer una fase:** cada bola de fase de la cola y de las portadas es un botón; al tocarla (con aviso de coste) `POST /api/analysis/{id}/redo-from/{fase}` (`ficha|capitulos|personajes|resumen|mapa|podcast`) apaga esa fase y las siguientes y la encola forzada (la ficha solo rehace la ficha; no se vuelve a trocear el libro).
- **Lectura sin spoilers:** en Capítulos, «Llevo leído hasta» guarda `Book.read_upto` (orden, desde 0, del último capítulo leído). El servidor filtra el detalle del libro (capítulos posteriores sin resumen y con `locked`, personajes solo si aparecen en lo leído y sin arco/citas/relaciones, sin resumen global, mapa ni podcast), restringe el chat a lo leído (sin ensayo ni fichas) y devuelve 403 al pedir el audio de lo bloqueado. La lectura continua se detiene sola en el límite porque los capítulos bloqueados no cuentan como resumidos.
- **Avisos propios:** campana en la barra lateral (y en el móvil; se oculta sola si ningún evento la usa, con el botón «Quitar la campana» de Mi perfil) con los avisos guardados en la base del usuario (`notifications`) y, opcional, un webhook genérico (POST JSON `app, evento, titulo, mensaje, book_id`) a una URL https pública (se rechazan direcciones privadas/locales). Tercer canal: **Telegram con el bot propio de cada usuario** (lo crea en @BotFather; en Mi perfil pega su token —`users.telegram_token`, cifrado como las claves de IA y nunca devuelto al cliente— y su `chat_id`; la pantalla trae el paso a paso). En Mi perfil → Avisos se elige por evento (libro analizado, libro con error, cola vacía, trabajo de Ajustes → Trabajos terminado, cuota de IA agotada y cuota restablecida; los de cuota avisan una vez por episodio) si avisa en la campana, en Telegram y/o en el webhook; el aviso de prueba los usa todos. Preferencias en `users.notif_prefs`; código en `services/notificar.py` y `workers/queue_manager._avisar_fin`.
- **Biblioteca**: rejilla de portadas con búsqueda por título o autor, filtros por **estado de lectura** (Todos, Por leer, Leyendo, Leídos, Compartidos) y por **estado del análisis** (Analizados, A medias, Procesando), cambio de portada y etiqueta de estado.
- Los libros en proceso o a medias muestran **seis bolas**, una por pestaña del libro (Ficha —con el autor—, Capítulos —con sus resúmenes—, Personajes, Resumen global, Mapa mental, Podcast): 🟢 hecha, 🟠 en curso o a medias, ⚪ sin empezar.
- **Cola de análisis** (botón de capas): libro activo con fase, modelo, línea de detalle y «última actividad hace X s» (aviso si pasan 2 min sin novedades), pausar, reanudar, quitar un libro y parar todo.

## 5. Pantallas

| Ruta | Pantalla |
|---|---|
| `/login`, `/register` | Acceso, verificación, recuperación, 2FA, Face ID |
| `/` | Biblioteca |
| `/upload` | Subir libro(s) |
| `/book/:id?tab=` | Libro (pestañas: `info`, `chapters`, `characters`, `summary`, `mindmap`, `podcast`, `chat`, `refs`) |
| `/authors` | Autores: biografía, bibliografía con «añadir a mi biblioteca», fusionar autores, quitar duplicados, borrar |
| `/friends` | Amigos: buscar, invitar, aceptar/rechazar, compartir libros |
| `/settings?tab=ia` | **Ajustes** (el botón con tu inicial): *Cuenta y seguridad* (Face ID, contraseña, 2FA, atajo) e *Inteligencia artificial* (claves, modelo, voz). Incluye **cerrar sesión** |

`/profile` y `/profile/api` redirigen a Ajustes.

### Pantalla del libro
- **Ficha**: sinopsis y «Sobre el autor» (con escucha). **Capítulos**: lista o línea de tiempo, resumen y eventos clave de cada uno, resumir/rehacer uno. **Personajes**: red interactiva y ficha (rol, descripción, personalidad, arco, relaciones, momentos y citas). **Resumen global**. **Mapa mental** (ramas expandibles, pantalla completa). **Podcast** (reproductor, guion, descarga MP3). **Diálogo** (§8). **Referencias** (enlaces a Google, Wikipedia, Goodreads, Lecturalia, Google Books, Amazon).
- Cada pestaña lleva su barra de **fase**: estado y botón para **rehacer** esa parte.
- Cabecera: portada editable, puntuación con estrellas, estado de lectura, **PDF del análisis** (se genera en el navegador con jsPDF), **compartir** con amigos, borrar, y los **controles de escucha** (§7).

## 6. El análisis (7 fases)

Cada libro pasa por las fases **en orden y no avanza sin terminar la anterior**. La cola es por usuario: un libro cada vez. El estado real de cada fase se calcula **con los datos** (no con banderas antiguas).

| Fase | Qué hace | Cuándo está completa |
|---|---|---|
| **1 Ficha** | Lee título, autor, descripción, idioma, ISBN y **carátula del propio archivo**; busca en Open Library y Google Books (a la vez); si falta carátula o sinopsis larga, busca en **tiendas online** (Amazon.es y TodosTusLibros, exigiendo mismo título y autor); descarga la carátula. Si sigue sin sinopsis, la **redacta la IA con el principio del libro**. Guarda cada dato según lo obtiene | Título y sinopsis (≥150 caracteres). Si no sale, se queda aquí con el error visible |
| **2 Capítulos** | EPUB: según el **índice** del libro (los archivos internos fuera del índice se unen al anterior); PDF: según su índice, con partes y sin portadas/créditos | Hay capítulos |
| **3 Resúmenes** | Resumen analítico y eventos clave de cada capítulo. Varios capítulos cortos por llamada; los largos, por trozos. **3 llamadas a la IA en paralelo**. Máx. 3 intentos por capítulo | Todos resumidos o marcados como fallidos (se ve en la ficha) |
| **4 Personajes** | Lista de personajes (los más mencionados, hasta 15) y ficha de cada uno con los capítulos donde aparece | Hay personajes |
| **5 Ensayo y mapa mental** | Ensayo global y mapa mental; si los resúmenes no caben en el contexto, se condensan por trozos | Hay ensayo (>100 caracteres) y mapa con ramas |
| **6 Podcast** | Guion de dos voces (ANA y CARLOS) y audio | Hay guion y audio. Si falla el audio, el guion se conserva |
| **7 Autor** *(complemento)* | Biografía (Wikipedia + IA) y bibliografía. **Si el autor ya existe en la biblioteca, la biografía se reutiliza y solo se actualiza la bibliografía** | No cuenta para «completo»; si falla, el libro sigue completo |

**Modelos de IA**: manda el **modelo predeterminado de Ajustes**; si falla o se agota su cuota, se prueban los demás modelos de los proveedores con clave (hasta 3 por proveedor). La lista sale de la API de cada proveedor (no hay nombres fijos; si el guardado ya no existe se usa el mejor del mismo proveedor). Gemini se llama con esfuerzo de razonamiento bajo. La cuota se controla **por modelo**; si no queda ninguno, la tarea **espera a que se renueve** y continúa sola (hasta 60 esperas).

**Robustez**: contadores contra bucles (3 intentos por fase), error visible en la ficha y en la cola, Redis con disco y **retoma automática** al arrancar el worker (redespliegue o reinicio), sin repetir lo ya hecho.

### Bibliografía del autor sin duplicados
`services/biblio_dedupe.py` deja **una entrada por obra**: (1) sin IA, clave de título normalizada (sin tildes, paréntesis, «nueva edición», «bolsillo»…) e ISBN compartido (ISBN-10 e ISBN-13 se igualan); (2) con IA, una llamada por ~80 títulos une traducciones y títulos distintos de la misma obra y propone el título canónico en castellano. Nunca une volúmenes con números distintos y, si la IA falla, queda el nivel 1. Cada entrada guarda `aliases` (otros títulos) e `isbns`, y con ellos se reconoce contra los libros de la biblioteca. La IA también marca como `descartada` lo que no es obra propia del autor (antologías, packs, libros de otros): no se borra, pasa al desplegable «Otros idiomas, ediciones modernas y antologías» y no cuenta. Si su respuesta no se entiende (cortada), el autor no se da por limpio. Lo ya guardado se limpia en cada actualización del autor (F7 o ↻), y la pantalla Autores también lo oculta al mostrarlo. Cada obra se muestra con su estado: **✓ ANALIZADO** (verde), **⏳ EN ANÁLISIS**, **○ SIN ANALIZAR** (libro de la biblioteca) o **○ NO ANALIZADO · fuera de la biblioteca**, con un resumen de totales arriba.

### Fechas de publicación
**Datos que faltan:** `fill_years_task` (tarea diaria, se pide al abrir la app) usa `enrich_work` para completar año, carátula (se descarga) y sinopsis de libros y fichas, y de las obras de las bibliografías (máx. 25 por autor y pasada, sin repetir la misma obra en 7 días; libros cada 3 días). Fuentes: Open Library, Apple Books (iTunes Search, ebooks `es`) y Google Books; si solo hay fecha de la edición digital, se usa como último recurso para el año.

`year` es el año de **primera publicación**. La lista de la biblioteca (`GET /api/books`) sale ordenada por `year` descendente (nulos al final) y la pantalla la mantiene. `fill_years_task` (fase ligera, no es de las 7) rellena los años que faltan con `find_publication_year` (Open Library y, si no, Google Books) en libros y bibliografías; la app lo pide al abrir, una vez al día.

### Cola y «Noche de trabajo»
La cola es serie por usuario: un libro activo y el resto esperando (`queue_manager.py`). Forzar un libro solo libera el hueco si el activo es ese mismo libro. `POST /api/analysis/resummarize-all` (botón «Noche de trabajo», Ajustes → IA) encola primero los autores (fase `7f`: biografía y bibliografía de nuevo) y después los libros: los que nunca se rehicieron, con `force` (fase 3 desde cero); con capítulos pendientes reanudan solo esos (al rehacer, todos se reinician, así que los hechos ya son del estilo nuevo); los que no tienen ni un «Apunte» ni pendientes se rehacen enteros. Sin cuota, la fase se reprograma (`QuotaRetry`) y la cola espera con el hueco ocupado.

### Trabajos en segundo plano (Ajustes → Trabajos)
**Orden del trabajo (de lo más rápido a lo más lento):** `_encolar_restyle` encola los libros del formato nuevo de menos a más capítulos pendientes; las pasadas de autores (`fix_authors_task`, `fill_years_task`) son lentas y, al arrancar, si hay libro activo o en espera en la cola (y no está pausada) terminan al momento con el estado «en cola» y la marca `espera_cola` (`_esperar_cola_de_libros`; no se usa `retry` con espera porque Celery retiene esas tareas y, con `worker_prefetch_multiplier=1`, bloquearían la cola de libros), y `queue_manager.lanzar_pasadas_pendientes` las lanza cuando la cola de libros queda vacía (al terminar el último libro o desde la autorreparación); así de día avanzan los libros y lo lento queda para la noche. Trabajos enseña un anillo de progreso del libro en marcha, capítulos y minutos estimados por libro en la cola, ritmo y tiempo restante.

**Orden de la pantalla (Ajustes → Trabajos):** 1) IA y estado del worker; 2) **«Haciendo ahora»**: lo que el worker ejecuta de verdad (hace una sola cosa a la vez, `--concurrency=1`) con pulso, barra viva y «última actividad hace N s»; 3) **«En cola · lo siguiente»** (y, en «Haciendo ahora», el botón **«Detener esta pasada y dar paso a los resúmenes»**: `POST /api/analysis/jobs/{fix_authors|fill_years}/parar` revoca la tarea del worker y deja la pasada «Detenida»; `…/reanudar` la vuelve a lanzar; una pasada detenida no se relanza sola al abrir la app ni al reiniciar), en orden (el libro que espera al worker, los libros en cola y los trabajos en cola) con el progreso del formato nuevo y el botón «Relanzar la cola ahora»; 4) Autores; 5) Pasadas en segundo plano.

`GET /api/analysis/jobs` resume: cuota de IA (`btq:<uid>:cuota_ia`, publicada por `ai_analyzer` al agotarse y borrada al responder un modelo), la cola, los resúmenes con «Apunte» (`Chapter.summary LIKE '%Apunte:%'`) y el estado de las pasadas sueltas (`btq:<uid>:job:<nombre>` con `job_set`: en cola / ejecutando / esperando cuota / terminado). `recover_all` (al arrancar el worker) relanza las pasadas sueltas que estaban en marcha y la fase `3r` activa (`btq:<uid>:aphases`).

### Cuota de IA y de voz
- **IA (fase 3 y demás):** se prueba el modelo de Ajustes y después hasta 8 modelos de cada proveedor con clave. Sin ninguno disponible, la fase se reprograma (`QuotaRetry`): reintento al reiniciarse la cuota (diaria: medianoche del Pacífico en Gemini, UTC en Groq/OpenAI; si no, 1-15 min), con un máximo de 60 reintentos. Un capítulo sin respuesta queda `pending` y solo pasa a `error` tras 3 rondas (contador `chfail:<id>` en Redis). `_finalize_book_status` ya no da la fase 3 por hecha si hay capítulos en `error`.
- **Voz:** si el motor elegido agota la cuota (`TTSQuotaError`) o falla, `get_tts_audio` sirve la voz de Microsoft equivalente (mismo género), la guarda en caché con su propio nombre y bloquea el motor 30 min (`_TTS_BLOCK`). `GET /api/analysis/tts/status` dice qué motores están bloqueados y hasta cuándo; la app lo muestra al empezar a sonar. Sin ninguna clave, `resolve_voice` ya elige Microsoft.

### Estilo de los resúmenes de capítulo
**Detallado** = resumen narrativo + recuadro «Apunte» (análisis ligero de 2-3 frases, último párrafo del resumen); **Breve** = los hechos clave. El audio lee «título. resumen» (sin hechos clave). El estado de la fase 3 en la biblioteca se calcula con los capítulos reales (`GET /api/books`: `missing3`).

El prompt (`_SUMMARY_SYSTEM` en `ai_analyzer.py`) pide un **resumen narrativo**: qué ocurre, en orden y en presente, con datos concretos del texto, sin valoraciones; longitud según el capítulo; un «Apunte:» final opcional; 3-8 hechos clave. Hasta la v2.11 el prompt pedía un análisis crítico (tono, simbolismos, psicología), por eso los resúmenes anteriores son de ese tipo. Las portadillas de parte (título «PARTE…»/«LIBRO…» con menos de 1.500 caracteres) se marcan `skipped`. Rehacerlos: botón en Ajustes → Inteligencia artificial o `POST /api/analysis/{id}/resummarize` (fase 3 con `force`; no toca personajes, ensayo ni podcast).

## 7. Escucha (lectura en voz alta)

- **Qué se puede escuchar** (una sola cosa suena a la vez): **sinopsis**, **biografía del autor**, **cada capítulo** (título + resumen + eventos clave), **cada personaje** (ficha), **resumen global**, **mapa mental** (una frase por rama) y el **podcast**.
- **Cabecera del libro** (siempre visible si hay algo que escuchar): **play/pausa** (si no suena nada, reanuda lo último o empieza el apartado que estás viendo), **parar**, casilla **«Seguir»** y el nombre de lo que suena. Controla también el podcast.
- **Cada apartado** tiene su botón de arranque (y pausa/parar mientras suena). Capítulos y personajes pasan solos al siguiente de su lista.
- **Lectura continua** (casilla «Seguir», activada por defecto): al acabar un apartado sigue con el siguiente que tenga contenido: Sinopsis → Autor → Capítulos → Personajes → Resumen global → Mapa mental. El podcast va aparte.
- **Audio persistente y punto de lectura**: los `<audio>` (lecturas y podcast) son elementos únicos del documento (`hostAudio` en `BookPage.jsx`), no de la pantalla; cada visita al libro adjunta sus propios listeners y retira los anteriores (`_ownerId`/`_detach`), y `useEffect` recupera el estado si algo sigue sonando. El punto de lectura sale de `utils/readAlong.js` (fracción = tiempo/duración) y `components/ReadText.jsx` marca la frase (fondo amarillo); en capítulos el texto medido es «título. resumen. Eventos clave: …» (`chapterSpoken`, debe coincidir con el del servidor).
- **Más control (cabecera):** saltos de −15 s/+15 s, **velocidad** (0,75–2×, recordada en el navegador) para lecturas y podcast, **temporizador de apagado** (15/30/45/60 min o al acabar el apartado), botón **↻ Audio** que borra el audio guardado de lo que suena y lo regenera, y **cola mixta** (botón ＋ en capítulos y personajes: p. ej. capítulos 3–6 y luego un personaje; al acabar el apartado pasa al siguiente de la cola). Al rehacer un apartado, el audio guardado se invalida solo: el nombre del archivo lleva el hash del texto (`…_<voz>_<hash>.mp3`) y se borran los de otra versión.
- **Posición**: se recuerda (navegador + base de datos) para reanudar donde lo dejaste, también en otro dispositivo. **Parar** la borra.
- **Voz y velocidad** en Ajustes. Hay **16 voces de Gemini** (gratis con tu clave de Gemini, con los límites diarios de la capa gratuita de Google) y **6 de OpenAI** (de pago). La voz decide el motor; si no hay clave de ese motor se usa la voz equivalente del otro (Kore / nova). Gemini devuelve PCM que se convierte a MP3 con `lameenc` (no hay ffmpeg en la imagen). Las muestras de voz se generan al pulsarlas (no se precargan) y se guardan. El audio se genera la primera vez (trozos de 1.500 caracteres en Gemini, 4 peticiones en paralelo, unidos en orden; el servidor responde cuando el archivo está completo) y se **guarda en caché por voz** (se reutiliza el audio de otra voz solo si no hay clave para generarlo con la elegida). Con «Seguir» activado, el cliente precarga el apartado siguiente (petición con `Range: bytes=0-0`: el servidor lo genera y lo guarda, solo viaja un byte) (`audio/<usuario>/tts_<libro>_<tipo>[_<id>]_<voz>.mp3`). En el móvil funciona con la pantalla bloqueada (Media Session).
- Podcast: con OpenAI, cada línea con una voz (ANA = shimmer, CARLOS = echo) concatenadas en un MP3; con Gemini, una sola llamada multi-voz (ANA y CARLOS) por bloques. Cuota agotada → HTTP 429 con mensaje.

## 8. Diálogo con el libro

Chat sobre el contenido del análisis. Además de resúmenes y fichas, la respuesta se apoya en **fragmentos del texto completo** del libro (los párrafos que mejor casan con la pregunta, solo de los capítulos leídos si hay límite) y cita el pasaje y el capítulo. **Cuatro modos**: Erudito, Escritor (habla como el autor), Crítico y Para niños. El modelo es «Auto» (el de Ajustes) o cualquiera de los modelos reales de las claves guardadas. Admite dictado por voz. El historial se guarda por libro y se puede borrar.

## 9. Compartir con amigos

Amistad por invitación (se acepta o rechaza). Un libro se **comparte** con un amigo: le aparece en su biblioteca como *Compartido* (solo lectura, apuntando al original). Puede ver el análisis y escucharlo; el audio se genera con su clave o, si no la tiene, con la del propietario. Quitar el libro compartido no toca el original.

## 10. Rutas del servidor (79)


### `auth.py` — prefijo `/api/auth`

| Método | Ruta | Qué hace |
|---|---|---|
| POST | `/api/auth/register` | Alta de usuario (envía correo de verificación) |
| POST | `/api/auth/verify` | Verifica el correo con el token |
| POST | `/api/auth/resend-verification` | Reenvía el correo de verificación |
| POST | `/api/auth/login` | Entrada con usuario y contraseña (puede pedir 2FA) |
| POST | `/api/auth/verify-2fa` | Segundo paso con código TOTP |
| GET | `/api/auth/me` | Usuario actual |
| POST | `/api/auth/change-password` | Cambia la contraseña |
| POST | `/api/auth/setup-2fa` | Genera el QR de TOTP |
| POST | `/api/auth/verify-setup-2fa` | Activa el 2FA con un código |
| POST | `/api/auth/disable-2fa` | Desactiva el 2FA |
| POST | `/api/auth/forgot-password` | Envía el enlace de recuperación (1 h) |
| POST | `/api/auth/reset-password` | Restablece con el token |

### `passkeys.py` — prefijo `/api/auth/passkeys`

| Método | Ruta | Qué hace |
|---|---|---|
| GET | `/api/auth/passkeys` | Lista las claves de acceso (Face ID / huella) |
| POST | `/api/auth/passkeys/register/options` | Inicia el alta de una clave |
| POST | `/api/auth/passkeys/register/verify` | Termina el alta |
| DELETE | `/api/auth/passkeys/{credential_id}` | Borra una clave |
| POST | `/api/auth/passkeys/login/options` | Inicia la entrada con clave |
| POST | `/api/auth/passkeys/login/verify` | Termina la entrada con clave |

### `users.py` — prefijo `/api/users`

| Método | Ruta | Qué hace |
|---|---|---|
| GET | `/api/users/profile` | Perfil (sin claves) |
| GET | `/api/users/shortcut-token` | Clave personal del atajo del iPhone |
| POST | `/api/users/shortcut-token` | Genera una clave nueva del atajo |
| GET | `/api/users/settings` | Claves (enmascaradas), modelo predeterminado y voz |
| PUT | `/api/users/settings` | Guarda claves, modelo y voz |
| GET | `/api/users/notifications` | Avisos de la campana (40 últimos y no leídos) |
| POST | `/api/users/notifications/read` | Marca los avisos como leídos |
| GET/PUT | `/api/users/notifications/prefs` | Eventos y webhook de los avisos |
| POST | `/api/users/notifications/test` | Envía un aviso de prueba |
| GET | `/api/users/ai-models` | Modelos reales de los proveedores con clave |
| POST | `/api/users/test-api` | Prueba una clave de IA |

### `books.py` — prefijo `/api/books`

| Método | Ruta | Qué hace |
|---|---|---|
| POST | `/api/books/upload` | Sube un PDF/EPUB y lo encola (F1-F6); 409 si ya existe (`?force=true` lo sube igualmente) |
| PUT | `/api/books/{book_id}/reading-progress` | Lectura sin spoilers: `read_upto` (null = sin límite) |
| POST | `/api/books/shortcut-upload` | Alta desde el atajo (Base64, clave en Authorization) |
| GET | `/api/books/` | Lista de libros |
| GET | `/api/books/{book_id}` | Ficha con capítulos y personajes |
| PATCH | `/api/books/{book_id}` | Edita datos, nota, estado de lectura, posición de escucha |
| PATCH | `/api/books/{book_id}/cover` | Cambia la carátula por URL |
| DELETE | `/api/books/{book_id}` | Borra el libro y su rastro |
| POST | `/api/books/{book_id}/cover/upload` | Sube una carátula propia |
| POST | `/api/books/shell` | Crea una ficha sin archivo (solo metadatos) |
| POST | `/api/books/{book_id}/upload-file` | Adjunta el archivo a una ficha |
| GET | `/api/books/{book_id}/download` | Descarga el archivo original |

### `analysis.py` — prefijo `/api/analysis`

| Método | Ruta | Qué hace |
|---|---|---|
| POST | `/api/analysis/{book_id}/phase1` | Rehace la fase 1 (ficha) |
| POST | `/api/analysis/{book_id}/phase2` | Rehace la fase 2 (capítulos) |
| POST | `/api/analysis/{book_id}/phase3` | Lanza desde la fase 3 |
| POST | `/api/analysis/{book_id}/phase4` | Rehace personajes |
| POST | `/api/analysis/{book_id}/phase3b` | Compatibilidad (análisis final) |
| POST | `/api/analysis/{book_id}/chapter/{chapter_id}/summarize` | Resume un capítulo a petición |
| POST | `/api/analysis/{book_id}/phase5` | Rehace ensayo y mapa mental |
| POST | `/api/analysis/{book_id}/podcast` | Rehace el podcast |
| POST | `/api/analysis/repair-all-events` | Repara eventos clave de todos los libros |
| GET | `/api/analysis/queue` | Estado de la cola (activo, en cola, info por libro) |
| POST | `/api/analysis/queue/pause` | Pausa la cola |
| POST | `/api/analysis/queue/resume` | Reanuda la cola |
| DELETE | `/api/analysis/queue` | Para y vacía todo |
| DELETE | `/api/analysis/queue/{book_id}` | Quita un libro de la cola |
| GET | `/api/analysis/{book_id}/status` | Estado y banderas del análisis de un libro |
| GET | `/api/analysis/{book_id}/podcast/audio` | Audio del podcast |
| GET | `/api/analysis/tts/sample` | Muestra de una voz |
| GET | `/api/analysis/{book_id}/tts/audio` | Lectura en voz alta: synopsis, author, global_summary, mindmap, chapter, character |
| GET | `/api/analysis/{book_id}/download` | Descarga el original (alias) |
| POST | `/api/analysis/authors/merge` | Fusiona dos autores |
| POST | `/api/analysis/authors/dedup-all` | Quita duplicados y unifica autores |
| POST | `/api/analysis/authors/dedup-books` | Quita libros duplicados de un autor |
| GET | `/api/analysis/authors/list` | Autores con sus libros |
| DELETE | `/api/analysis/authors/delete` | Borra un autor y sus libros |
| POST | `/api/analysis/authors/reidentify` | Rehace biografía y bibliografía |
| GET | `/api/analysis/tasks/{task_id}/status` | Estado de una tarea |
| POST | `/api/analysis/{book_id}/reidentify-book` | Vuelve a identificar un libro |
| POST | `/api/analysis/{book_id}/reanalyze-characters` | Rehace los personajes |
| POST | `/api/analysis/{book_id}/clear-jobs` | Limpia trabajos de un libro |
| POST | `/api/analysis/{book_id}/cancel` | Cancela el análisis |

### `chat.py` — prefijo `/api/chat`

| Método | Ruta | Qué hace |
|---|---|---|
| GET | `/api/chat/{book_id}/history` | Historial del diálogo |
| POST | `/api/chat/{book_id}/send` | Pregunta al libro (modo y modelo) |
| DELETE | `/api/chat/{book_id}/clear` | Borra el historial |

### `social.py` — prefijo `/api/social`

| Método | Ruta | Qué hace |
|---|---|---|
| GET | `/api/social/search-users` | Busca usuarios |
| GET | `/api/social/friends` | Amigos |
| GET | `/api/social/requests` | Solicitudes |
| POST | `/api/social/invite` | Invita |
| POST | `/api/social/accept/{request_id}` | Acepta |
| POST | `/api/social/reject/{request_id}` | Rechaza |
| POST | `/api/social/remove/{friend_id}` | Quita un amigo |
| GET | `/api/social/book-shares/{book_id}` | Con quién se comparte un libro |
| POST | `/api/social/share` | Comparte un libro |
| POST | `/api/social/unshare` | Deja de compartirlo |

## 11. Integración con el agente del NAS (fuera de este repositorio)

El agente de Miki **lee** la base de BookTracker en solo lectura (`libros_query.py`: qué lee, leídos por año, ficha, capítulos, personajes) y mantiene un **índice del texto completo** de los libros (`libros_texto.db`, se actualiza cada día a las 03:30) para buscar pasajes. No escribe nada en BookTracker. Detalle en la ficha del proyecto del panel (`booktracker.md`).

## 12. Puntos débiles conocidos (revisión del 1/1/2027)

- El audio en caché **no se invalida** al rehacer el análisis (ensayo, mapa…): puede sonar la versión anterior hasta borrar el audio.
- **Parar** la escucha pide confirmación y borra la posición guardada; no hay «pausa larga» ni temporizador de apagado.
- Pruebas automáticas solo de la voz (`tests/test_tts.py`) y la simulación del análisis; sin integración continua.
- El PDF del análisis carga `jsPDF` desde un CDN externo en el momento de generarlo.
- La lectura en voz alta y el podcast requieren clave de **Gemini o de OpenAI** (según la voz). La voz de Gemini se probó solo contra una API simulada (`tests/test_tts.py`); los límites de la capa gratuita son estrictos y pueden cambiar.
- Las tiendas online limitan las consultas automáticas: pueden responder 403/503 y entonces la sinopsis se redacta con la IA.
- Quedan ficheros sueltos en el repositorio (`backend/app/api/analysis.py.new`, `scratch/`, `temp_db/`) y documentos históricos en la raíz.

## 13. Cómo mantener esta documentación

Todo cambio de funcionamiento se refleja en este documento, en el `README` (resumen), en `CHANGELOG.md` y, si cambia el uso, en `Manual_Usuario_BookTracker.md`.
