# 📋 CHANGELOG

> Historial a partir de la v2.0.2 reconstruido desde el repositorio el 1/1/2027. El detalle de cómo funciona cada cosa está en [`docs/FUNCIONAMIENTO.md`](docs/FUNCIONAMIENTO.md).

## [2.14.0] - 2027-01-02

### 🧹 Pestaña Trabajos retirada
- Terminado el formato nuevo (1745 de 1745 capítulos con «Apunte») y la revisión de autores, se quita la pestaña **Trabajos** de Ajustes y sus rutas. Se mantienen los arreglos de la cola (no aborta libros completos, reintentos, pasadas lentas al final, recuperación tras reinicio) y los avisos.

### 🔧 Cola del formato nuevo
- Trabajos muestra el nombre del autor (etiqueta AUTOR) cuando la fase de autor corre a través de un libro, y tras un reinicio se retoma la fase de autor en curso.
- Migración única `autores_v3`: encola la fase de autor (foto y biografía) de los autores a los que les falta alguna y deja la limpieza de bibliografías con IA para cuando la cola de libros esté vacía.
- Corrección: las pasadas de autores ya no se reprograman con espera (bloqueaban la cola de libros); terminan y se relanzan solas cuando la cola de libros se vacía.
- Orden de trabajo de más rápido a más lento: primero los libros (menos capítulos pendientes antes) y las pasadas de autores al final, cuando la cola de libros esté vacía. Trabajos con anillo de progreso, minutos estimados por libro y ritmo.
- Trabajos: botón para detener una pasada de autores (que ocupa el único hueco del worker) y darla por reanudable más tarde.
- **Arreglo importante:** la consulta de la cola daba por terminado el libro en marcha si ya estaba completo (los del formato nuevo, autores o podcast), saltaba al siguiente y abortaba el trabajo sin hacer nada; por eso la cola «pasaba muy rápido». Ahora solo limpia restos viejos (sin novedades desde hace 15 min y sin trabajo propio en marcha).
- Se relanza sola si queda parada con resúmenes por hacer; el lote de apuntes se reintenta 3 veces (antes un fallo de la IA se tragaba y el libro pasaba por la cola sin completarse) y, si la IA no responde, la cola espera y retoma. Trabajos muestra el estado del worker y un botón «Relanzar la cola ahora». En la cola de la Biblioteca, estas entradas explican lo que hacen en vez de mostrar las seis bolas.

### 🔈 Reproductor
- Saltos de ±15 s, velocidad en la cabecera, temporizador de apagado, cola mixta (capítulos y personajes) y botón «↻ Audio». El audio guardado lleva el hash del texto y se invalida solo al rehacer un apartado.

### 🛡️ Lectura sin spoilers
- «Llevo leído hasta» en Capítulos: resúmenes, personajes, chat y audio solo usan lo leído; resumen global, mapa y podcast quedan bloqueados.

### 💬 Diálogo con citas
- El chat busca en el texto completo del libro y cita el pasaje y el capítulo.

### 🟢 Rehacer una fase
- Las bolas de fase son botones que rehacen ese apartado y los siguientes (con aviso de coste). Arreglo: al forzar, los capítulos pendientes con resumen antiguo se rehacen.

### 📚 Subida y búsqueda
- Detección de duplicados al subir (hash del archivo y título) antes de gastar cuota; búsqueda de autores por el título de una obra y búsqueda de biblioteca sin tildes y por varias palabras.

### 🔔 Avisos propios
- Eventos: libro analizado, libro con error, cola vacía, trabajo de Trabajos terminado, cuota de IA agotada y cuota restablecida.
- Campana dentro de la app, **Telegram con el bot propio de cada usuario** (token cifrado y chat_id, con guía paso a paso en Mi perfil) y webhook genérico opcional; eventos elegibles en Mi perfil.

## [2.13.0] - 2027-01-02

### 👤 Autores
- **Carga mucho más rápida:** el servidor lee una sola bibliografía por autor, la respuesta va comprimida, el recuento se calcula una vez y, al volver, se ve al momento lo último cargado.
- **Recuentos:** la limpieza con IA se cortaba en bibliografías largas y daba el autor por limpio sin unir nada. Ahora admite respuestas largas, reintenta si no se entienden y aparta antologías, packs y obras ajenas al desplegable (no se borra nada). Las frases de la IA coladas como títulos ya no cuentan.
- **Móvil:** botón «Volver a Autores» al final de la ficha, que deja a la vista el autor que estaba abierto.

## [2.12.0] - 2027-01-01

### 🌍 Ediciones en otros idiomas
- Las obras de la bibliografía que son **ediciones en otro idioma** (se detecta con el idioma real del ISBN en Open Library) se guardan con el **título real de esa edición** y salen aparte, en «Ediciones en otros idiomas (N)» con la etiqueta «Edición en finés/francés…». Antes la IA les inventaba un título en español (p. ej. «La sirena» era la edición finesa «Purppuraverkko» de «La red púrpura»).

### 🖼️ Datos que faltan (carátula, sinopsis y año)
- Una tarea diaria (al abrir la app) completa **año de publicación, carátula y sinopsis** de los libros y fichas que no los tienen y de las **obras de las bibliografías de los autores**, con Open Library, Apple Books (ebooks en español) y Google Books (con espera si limita). Las tiendas online (Amazon, TodosTusLibros) bloquean las consultas desde el servidor y no se usan aquí. Limpia el título de búsqueda (punto final, repetición bilingüe). Si no hay coincidencia segura de título y autor, no se rellena nada.

### 🔈 Qué libro suena
- **Altavoz intermitente sobre la portada** del libro que está sonando (lecturas o podcast) en la biblioteca, incluso si estás en otra pantalla (`utils/nowPlaying.js`, `utils/audioHost.js`).

### 👤 Autores: foto, sin ediciones repetidas y sin obras que no son suyas
- **Foto del autor** (Wikipedia) junto a la biografía y como avatar en la lista; los **años de vida** se guardan para saber si una «obra» es una edición moderna.
- **El mismo libro en varios idiomas se une**: títulos con el artículo al final («Laberinto de los espíritus, El»), «T/D», catalán/italiano/español parecidos, y un título con su traducción detrás; las ediciones en otro idioma se reconocen también por el **grupo del ISBN** (978-88 italiano, 978-2 francés…). Los packs, estuches y antologías («4 Books Collection Set», «L'Ombra del vent + El Joc de l'Àngel») no cuentan como obras.
- **Ediciones modernas y antologías** de un autor fallecido (año de la edición muy posterior a su muerte: p. ej. Mary Shelley con libros de 2019-2021) van a un desplegable aparte, con las ediciones en otros idiomas. Al buscar en Google Books, solo se aceptan libros donde el autor es el primero de, como mucho, dos autores.
- Se quita el recuadro vacío «Selecciona un autor…».
- **Carátulas que faltan** (137 fichas sin portada, 118 con ISBN): la pasada de completado busca la portada por ISBN (Open Library, Apple Books) antes que por título, sin tope en las fichas, y se lanza también al abrir Autores (como mucho una pasada por hora).

### 🔒 Archivos con DRM o texto ilegible
- Al detectar la estructura, el análisis **comprueba si el archivo tiene DRM** (EPUB con `rights.xml` o capítulos/imágenes cifrados; PDF con contraseña) **o si el texto extraído es ilegible** (menos del 70 % de letras), y se detiene con un mensaje claro («Sube una copia sin DRM») en lugar de resumir basura y gastar cuota de IA. La ofuscación de fuentes del EPUB no cuenta como DRM. No se intenta quitar ninguna protección.

### 🧭 Trabajos: una sola tarjeta para la cola y el formato nuevo
- «Cola de análisis» y «Resúmenes en el formato nuevo» eran el mismo trabajo: ahora son **una tarjeta** con la explicación de lo que hace, **qué libro se procesa ahora**, la barra de progreso y la lista **«Por hacer»** con los capítulos que le quedan a cada libro (el activo resaltado).

### ✍️ Formato nuevo: se añade el «Apunte», no se rehace el resumen
- Rehacer los capítulos enteros era lento y la IA solo añadía el «Apunte» en 4 de cada 10. Ahora la fase `3r` **añade el «Apunte» a los resúmenes que no lo tienen a partir del propio resumen** (lotes de 10 capítulos, sin volver a leer el texto): mucho más rápido y fiable, y los resúmenes narrativos que ya tenían se conservan. Si la IA falla, el resumen queda como estaba; sin cuota, espera.

### 🔁 Rehacer resúmenes: sin repeticiones y con nombre claro
- **Causa de la impresión de que «lo repite»:** la tarea que rehace los resúmenes al formato nuevo aparecía en la cola como un análisis normal («Estación 3 iniciada…», todas las bolas en verde) y además volvía a escoger capítulos que empezaban con «El capítulo explica…», algo natural que la IA no siempre evita.
- Ahora **solo cuenta el «Apunte»** como criterio, **cada capítulo se rehace una sola vez** aunque la IA no lo añada (`btq:<uid>:restyle_done`), y en la cola sale como «*Libro* · rehacer resúmenes» con el mensaje «Formato nuevo: N de M resúmenes rehechos».

### 📱 Ajustes con desplegable
- En el móvil los apartados de Ajustes (Cuenta y seguridad · Inteligencia artificial · Trabajos) son un **desplegable** (las pestañas no cabían y la tercera quedaba oculta); en pantalla grande siguen las pestañas.
- Las migraciones únicas tras un despliegue (re-encolar el formato nuevo de los resúmenes, relanzar el arreglo de autores) se lanzan también **al abrir Ajustes → Trabajos**, no solo al abrir la biblioteca.

### 📊 Ajustes → Trabajos
- Nueva pestaña **Trabajos** en Ajustes (se actualiza cada 5 s): **¿hay cuota de IA?** (y, si no, a qué hora se reintenta), la **cola de análisis** (libro activo, fase, modelo y los que esperan), el avance de los **resúmenes en el formato nuevo** y del **arreglo de autores** (idioma de las ediciones, bibliografías limpiadas, fotos, biografías, carátulas y sinopsis), y el estado de cada **pasada en segundo plano** (en cola, en marcha, esperando cuota, terminada). Endpoint `GET /api/analysis/jobs`.
- Las pasadas sueltas (`fix_authors`, `fill_years`) guardan su estado en Redis y **se retoman solas tras un reinicio** (antes se perdían); el modo «rehacer al formato nuevo» también se retoma como tal (`aphases`).
- La cuota agotada de IA se publica en Redis (`cuota_ia`) para que la vea el panel.

### ⏳ «Arreglar autores» espera la cuota
- Si la IA no responde (sin cuota) mientras se limpian las bibliografías, **el trabajo se queda en espera y se reintenta solo** (hasta que se restablezca la cuota: espera hasta el reinicio conocido o 2-30 min crecientes, hasta 200 reintentos) en vez de terminar dejando esas bibliografías sin limpiar. La pasada de carátulas y años se ejecuta cuando termina.

### 📝 Todos los resúmenes al formato nuevo («Apunte»)
- Se rehacen los capítulos con el **formato antiguo**: los que no terminan con el «Apunte» o empiezan con «En este capítulo…» (ahora 1.074 capítulos de 31 libros). Nueva fase de cola `3r` (`restyle`): solo toca esos capítulos, el libro sigue «analizado» mientras tanto y, si la IA falla, se conserva el resumen anterior. Sin cuota, la cola espera y sigue sola.
- **Se lanza sola una vez** la primera vez que se abre la app tras el despliegue (migración `apunte_v1`), y «Noche de trabajo» también la incluye por si queda algo.
- Corregido un fallo de fondo: un capítulo «pendiente» que aún conservaba su texto antiguo contaba como resumido, así que el «rehacer» forzado no lo repetía.

### 🧹 Autores sin botones de mantenimiento
- Se quitan de la cabecera de Autores los botones **«Limpiar duplicados»** y **«Fusionar autores»** (los duplicados y las traducciones los resuelve ahora «Noche de trabajo: arreglar autores»). El código de fusión sigue en el servidor por si hace falta.

### 👤 Ficha del autor con cabecera fija (móvil)
- Arriba de la ficha queda fija una **cabecera con «‹ Autores» y el nombre del autor** mientras se desplaza por su biografía y sus libros, para volver atrás en cualquier momento. La barra es `position: fixed` y cubre también la zona de la hora (área segura del iPhone, `env(safe-area-inset-top)`): como `sticky`, el texto pasaba por encima de ella.

### 🧩 Mismo libro en varios idiomas: lo resuelve el botón
- La IA de la limpieza ve **toda la bibliografía de un autor de una vez** (hasta 350 títulos, antes trozos de 80 que separaban las traducciones), con el **año** y el **idioma** de cada título y **con los libros de tu biblioteca** (fichas incluidas). Agrupa la obra con su traducción (*The Da Vinci Code* / *El código Da Vinci*, *El último secreto* / *El secreto de los secretos*, *El gran engany* / *La conspiración*).
- La pantalla de autores **usa esos grupos**: las fichas que son la misma obra que un libro analizado desaparecen de «no analizados», y las fichas que son la misma obra entre sí se unen (fusión transitiva por alias). Antes una entrada de la bibliografía que coincidía con una ficha se descartaba antes de poder unir las demás.
- Con alias simulados de la IA para Dan Brown, las tres repeticiones quedan unidas (de 17 a 14 obras). Lo real depende de que la IA responda (cuota).

### 🌙 «Noche de trabajo: arreglar autores»
- El botón de Ajustes → IA **arregla ahora los autores**: tarea `fix_authors_task` (foto y años de vida, idioma de las fichas, idioma real de las ediciones de cada bibliografía —las de otro idioma se marcan y recuperan su título real—, y bibliografías limpias con la IA: repetidos, antologías y traducciones; se rehacen las ya limpiadas con reglas antiguas, versión `RC_VERSION`), y a continuación la pasada de completado de carátulas, sinopsis y años. Pide de nuevo la biografía (fase 7) solo a los autores sin ella o con una muy corta, y reanuda los capítulos pendientes. Ya no rehace biografías ni bibliografías enteras de todos los autores.

### 📚 Bibliografías menos cortas (Dan Brown)
- **Corregido:** el idioma deducido del grupo del ISBN escondía como «edición extranjera» obras reales con título en español (Dan Brown: 16 de 17 obras, entre ellas *Origen*, *La fortaleza digital* o *Ángeles y demonios*, por tener ISBN finlandés, neerlandés o de Amazon). Ahora solo se considera edición en otro idioma lo que dice el **idioma real** (de la ficha o el de la edición en Open Library), y el español, catalán, gallego, euskera e **inglés** no cuentan como «otro idioma».
- La pasada de completado consulta el **idioma de las fichas** que no lo tienen (hasta 150 por pasada) para separar bien las ediciones extranjeras.
- Títulos cortos casi iguales (*Infierno* / *Inferno*, *Origen* / *Origin*) se unen si las fechas no se contradicen; «Travel Journal» y similares no cuentan como obras.
- **Mientras se completan los idiomas**, algunos autores con muchas ediciones (Bram Stoker, Brian Tracy) mostrarán temporalmente más entradas de las reales.

### 🔎 Buscador y filtros de autores
- **Buscador** por nombre o apellido (sin tildes, varias palabras en cualquier orden: «ruiz zafon», «tracy brian»).
- **Filtro por inicial del apellido** (A-Z y #): las letras sin ningún autor —con la búsqueda y el estado actuales— salen **atenuadas**; pulsar la letra activa la quita.
- **Estado**: Todos · Con analizados · Sin analizar. Contador «N de M autores» y «Quitar filtros».
- La lista pasa a ordenarse **por apellido** (antes, por nombre de pila).

### 👤 Ficha del autor a pantalla completa (móvil)
- En el móvil, al abrir un autor su ficha (foto, biografía y libros) **ocupa toda la pantalla**, sin la rejilla encima, con un botón **«‹ Autores»** arriba para volver a la lista. Si vienes de un libro, se abre directamente su ficha.

### 👤 Autores en dos columnas (móvil)
- En el móvil la lista de autores es una **rejilla de dos columnas** con la foto grande y el nombre debajo; con un autor abierto, la rejilla se recorta al 44 % de la pantalla para que se vea su ficha.

### 👤 Autores: foto grande, volver al autor y variantes del mismo libro
- **Foto del autor más grande**: retrato de 60×76 px en la lista (antes un círculo de 36) y de 120×150 en su ficha (se quita la foto pequeña duplicada de la biografía).
- **Al volver atrás desde un libro, se sigue en el autor** (y en la misma pestaña Todos / Analizados / No analizados) en lugar de ir a la Biblioteca: el botón de la ficha del libro pone «‹ Autor» cuando se llegó desde un autor, y la selección se recuerda también en la sesión (`authors_nav`).
- **Variantes del mismo libro** (Trágate / Tráguese / Trague ese sapo): se unen si tienen la misma fecha de publicación y el título casi igual; si a alguna aún le falta la fecha, se exige un parecido mayor; y también la misma fecha con la misma carátula. Con la bibliografía real: Brian Tracy 222 → 206, Sidney Sheldon 192 → 167; Carmen Mola y Mikel Santiago no cambian.

### 🔢 Un solo recuento de obras por autor
- El número de «libros» de la lista lateral (p. ej. 149 en Bram Stoker) y el de la ficha del autor (1 analizado + 29 no analizados) salían de cuentas distintas; ahora ambos usan la misma función (`buildObras`): analizados + no analizados, sin repetidos, antologías, ediciones extranjeras ni modernas.

### 🖼️ Más carátulas, fotos y menos repeticiones
- **Carátulas por ISBN también con las imágenes de Amazon** (sin cuenta): en una prueba con 24 fichas sin portada salieron 10.
- **Fotos de autores**: si el título exacto de Wikipedia no existe, se busca y se prueba el primer resultado con el apellido (9 de 18 autores de la biblioteca tienen foto; Carmen Mola, Mikel Santiago y otros no tienen página con foto). La lista de autores se refresca sola a los 20 s, 1, 2,5 y 5 min para que aparezca lo que el servidor va completando.
- **Lista de autores sin hueco**: sin autor seleccionado, la lista ocupa todo el espacio (antes quedaba recortada a 200-250 px con un vacío debajo).
- **Menos libros repetidos**: «Título» y «Título: subtítulo» / «¡Título! subtítulo» / «Título/ traducción» se unen (si el título tiene 3 o más palabras), y dos ediciones con la misma base de título y la misma carátula también.

### 👤 Autores: una sola lista
- La bibliografía de cada autor es **una sola lista ordenada del más moderno al más antiguo**, y cada libro indica si está **✓ ANALIZADO** o **○ NO ANALIZADO** (con carátula, año y sinopsis). Los filtros «Todos / Analizados / No analizados» siguen; las ediciones en otros idiomas y las modernas, en un desplegable al final.

### 👤 Autores: dos bloques (sustituido por la lista única)
- La bibliografía de cada autor se muestra en **solo dos bloques: «Analizados» y «No analizados»**. «No analizados» junta las fichas de tu biblioteca sin analizar y las obras del autor que aún no tienes, sin repetir, cada una con carátula, año y sinopsis (las ediciones en otros idiomas, en un desplegable al final). Desaparece la distinción «en mi biblioteca sin analizar» / «fuera de la biblioteca».
- **Corregido:** la lista de autores no enviaba a la pantalla los alias, ISBN y el idioma de las ediciones, así que la unión de traducciones y el desplegable de ediciones en otros idiomas no podían funcionar.

### 🕘 Hora correcta en los avisos
- «Reintento a las 08:30» salía en UTC (el servidor) y no en tu hora: ahora todos los avisos (cuota de IA, cuota de voz) usan la hora de España (`APP_TZ`, por defecto Europe/Madrid), y el aviso de la cola muestra la hora del reintento real (la espera efectiva crece con los reintentos). Dependencia nueva: `tzdata`.

### 🔢 Contador de la cola
- El número del botón de la cola (biblioteca) cuenta lo mismo que el panel: el activo y los de la cola; un libro «en proceso» fuera de la cola es un caso transitorio (se recupera solo) y se cuenta una vez. Antes usaba el mayor de dos cuentas y podía decir 1 cuando el panel mostraba 2.

### 🩹 Cola autorreparable
- Regla: **un libro en proceso siempre está en la cola**. Si figura «en proceso» y no está en la cola, ni activo, ni con actividad en los últimos 2 minutos (p. ej. «Optimismamente», que aparecía en «Procesando» sin estar en la cola tras volver a subir su archivo) se **vuelve a encolar solo**; se comprueba al consultar la cola, como mucho una vez por minuto y un reintento por libro cada 30 minutos.

### 🔵 Bolas de estado como las pestañas
- Las bolas de las portadas y de la cola son ahora **seis, una por pestaña del libro** (Ficha con el autor · Capítulos con sus resúmenes · Personajes · Resumen global · Mapa mental · Podcast), para que coincidan con lo que se ve dentro del libro. Antes eran siete fases y los resúmenes (fase 3) salían aparte del punto «Capítulos» de la pestaña.

### 🌙 Noche de trabajo y cola
- **Corregido: la cola perdía los libros anteriores.** Al forzar un libro se liberaba el hueco del que estaba trabajando, así que se lanzaban en paralelo sin que la cola los recordara (solo se veía el último). Ahora solo se libera el hueco si es el mismo libro; los demás esperan su turno.
- **«Noche de trabajo» renueva solo los autores con problemas**: sin biografía o con menos de 1.000 caracteres, bibliografía sin unificar, de más de 120 obras o con menos del 30 % con año y portada.
- **El ↻ de un capítulo ya usa la cola de proceso**: pone el capítulo como pendiente y reanuda el libro (este y los demás pendientes, uno tras otro, con espera si no hay cuota). Antes lanzaba una tarea suelta sin cola ni espera por cuota, y un fallo dejaba el libro en error.
- **Corregido: la fase se daba por fallida por cuota en una hora.** Tras 60 reintentos con esperas de ~1 minuto, 5 libros quedaron «A medias» y la cola pasó al siguiente. Ahora las esperas crecen (2, 4, 6… hasta 30 min) y el límite es de 200 reintentos (más de dos días). Pulsar de nuevo «Noche de trabajo» reanuda solo los capítulos pendientes de cada libro.
- **«Noche de trabajo» ya no rehace libros enteros**: solo completa los capítulos pendientes y renueva los autores con problemas (ya se rehicieron todos los libros; así se puede pulsar sin riesgo).
- **«Noche de trabajo: rehacer todo»** (Ajustes → IA): pone en la cola, uno tras otro, la biografía y bibliografía de cada autor y los resúmenes de capítulos de cada libro (los ya rehechos solo completan lo pendiente; se reconocen porque llevan «Apunte»). Sin cuota de IA, la cola espera y sigue sola. Recalcula el estado de los libros que se quedaron en «queued» sin estarlo.

### 🧭 Estado real de un libro
- **Un libro con capítulos sin resumir ya no sale «Analizado»**: la biblioteca calcula la fase de resúmenes con los capítulos reales (antes bastaba con que hubiera capítulos). Sale «A medias», y mientras esté en la cola, **«En curso…»** o **«⏸ En pausa · cuota»** si espera a recuperar la cuota de IA.
- Los apartados sin texto (portadas, «info.xhtml», menos de 200 caracteres) no cuentan como capítulo por resumir, ni en la biblioteca ni al cerrar la fase 3 («The Monk Who Sold His Ferrari» salía «A medias» por uno).
- **Resumen detallado sin «hechos clave»** (están en la vista Breve): resumen narrativo y, al final, un **«Apunte»** de análisis ligero de 2-3 frases en un recuadro. El audio tampoco lee ya los hechos clave.

### 📚 Bibliografía (segunda pasada)
- Las obras casi idénticas a un libro de tu biblioteca (p. ej. «La núvia gitana» / «La novia gitana») se ocultan sin necesidad de IA; las demás traducciones («La fiancée gitane», «La Xarxa Porpra») se unen con IA en la limpieza diaria (solo se da por hecha si la IA respondió; si no, se reintenta).
- Se descartan las «frases» que se colaron como título (p. ej. «El nombre de Carmen Mola es un seudónimo…») y se desactiva la traducción título a título, que era la que las producía.

### 🔊 Escucha
- **El audio ya no se para al cambiar de menú dentro de la app** (Biblioteca, Autores, Amigos…): los elementos de audio viven fuera de la pantalla del libro; al volver al libro se recupera el estado de los botones. Si el apartado que suena termina mientras estás en otra pantalla, la lectura continua sigue con el siguiente. Al abrir otro libro, el audio del anterior sigue hasta que inicies otro.
- **Punto de lectura**: mientras suena la sinopsis, el autor, el resumen global o un capítulo, la frase que se lee se marca con fondo amarillo y la pantalla la sigue (posición aproximada, repartida por caracteres según el avance del audio).
- **Capítulos: «Breve» y «Detallado» ahora se distinguen**: Breve = solo los hechos clave de cada capítulo (o dos frases del resumen si no los tiene); Detallado = resumen completo + hechos clave.

### 📅 Fechas de publicación
- **La biblioteca se ordena por fecha de publicación, el más moderno primero** (sin fecha, al final); igual que las listas de cada autor.
- **Búsqueda del año de publicación** de todos los libros (y obras de las bibliografías) que no lo tienen: Open Library (primera publicación) y, si no, Google Books (fecha más antigua de las ediciones que coinciden en título y autor). Se lanza sola como mucho una vez al día al abrir la app (`POST /api/analysis/fill-years`).

### ⏸️ Cuota de IA y de voz
- **Voz de Microsoft (Edge) gratis, sin clave y sin cuota**: 3 voces en español de España en Ajustes. Es además la **reserva automática**: si Gemini u OpenAI se quedan sin cuota (o sin clave), el audio suena con la voz de Microsoft del mismo género y se avisa («Cuota de voz de Gemini agotada… se volverá a intentar sobre las HH:MM»). Dependencia nueva: `edge-tts` (servicio de lectura de Edge, no oficial).
- **Resúmenes: un capítulo fallado ya no da la fase por buena.** Si ningún modelo responde, el capítulo queda pendiente y la fase se **pausa con temporizador** y reintenta (15 min; si la cuota es diaria, hasta su reinicio: medianoche del Pacífico en Gemini, UTC en Groq/OpenAI). Solo tras 3 rondas fallidas un capítulo se marca como fallado. Al reanudar se muestra «IA disponible de nuevo».
- Se prueban hasta 8 modelos por proveedor antes de rendirse (antes 3).
- **Autores**: la bibliografía une traducciones con los libros de tu biblioteca («La núvia gitana», «La fiancée gitane» cuelgan de «La novia gitana»), y en la lista de tu biblioteca no se repite la misma obra (ficha vacía «El infierno.» junto a «El infierno» analizado).

### 📖 Resúmenes
- **Resumen narrativo en lugar de análisis crítico**: cada capítulo cuenta qué ocurre (en orden, con nombres, lugares y el giro final) para poder recordar la lectura; solo un «Apunte:» final de una o dos frases. Sin valoraciones de tono ni simbolismos. Tamaño según el capítulo (80-400 palabras) y 3-8 hechos clave.
- **Línea de tiempo**: muestra el resumen completo (antes lo cortaba a 200 caracteres y en cursiva) y, debajo, los «Hechos clave».
- **Botón «Rehacer resúmenes» en la pestaña Capítulos** de cada libro (con confirmación), para probar el estilo nuevo libro a libro.
- Las portadillas de parte («CUARTA PARTE», «LIBRO II») ya no se resumen.
- Nuevo: rehacer los resúmenes de un libro (`POST /api/analysis/{id}/resummarize`) o de todos (`/resummarize-all`, botón en Ajustes → IA).

### 📚 Autores
- **Bibliografía sin duplicados**: una entrada por obra (nuevas ediciones, reediciones y traducciones se unen; ISBN-10/13 igualados; la IA solo agrupa y nunca une volúmenes distintos). Estado claro de cada obra (analizada, en análisis, sin analizar, fuera de la biblioteca) y resumen de totales.

### 🔊 Voz
- **Errores de audio con motivo**: si el audio no carga, el aviso explica por qué (cuota agotada, falta de clave, servidor reiniciándose).
- **Bola de «Capítulos» fiel a los resúmenes**: la pestaña solo se pone verde cuando todos los capítulos con texto están resumidos, y naranja si están a medias; al rehacer los resúmenes, la fase 3 vuelve a naranja hasta terminar.
- **Misma voz en todo**: el audio en caché de *otra* voz solo se reutiliza si no hay clave para generarlo con la voz elegida (libros compartidos sin claves propias). Antes, un audio antiguo de otra voz (p. ej. la sinopsis) ganaba a la voz elegida en Ajustes.
- **Pestaña Capítulos sin botonera duplicada**: se quitan Escuchar/Pausar/Parar de la cabecera de la pestaña (quedan los de la cabecera del libro y los de cada capítulo).
- **Precarga del siguiente apartado**: mientras suena uno (con «Seguir» activado) se pide ya el audio del siguiente para que el servidor lo genere y lo guarde; al llegar su turno arranca al instante. Trozos de Gemini a 1.500 caracteres.
- **Audio que arranca antes**: el texto se divide en trozos pequeños (2.200 caracteres en Gemini) que se sintetizan **en paralelo** (4 a la vez, en Gemini y en OpenAI) y se unen en orden; el tiempo de espera es el del trozo más lento, no la suma.
- **Voces de Gemini** (16, gratis con tu clave dentro de los límites de Google) además de las de OpenAI; selector de voz y velocidad en Ajustes; muestras bajo demanda; podcast multi-voz; aviso claro si se agota la cuota. Dependencia nueva: `lameenc`.

## [2.11.0] - 2027-01-01

### ⚙️ Análisis
- **Modelo de Ajustes primero**; el catálogo sale de la API de cada proveedor (fuera Gemini 1.5 y Mixtral, retirados), cuota por modelo y espera automática cuando se agota.
- **No se pasa de fase sin terminar la anterior.** Fase 1 completa = título + sinopsis; fase 7 nueva (biografía y bibliografía del autor, reutilizando la biografía si el autor ya existe).
- **Fase 1 sin IA** salvo la sinopsis de respaldo: carátula, descripción, idioma e ISBN del propio archivo; Open Library y Google Books en paralelo; **tiendas online** (Amazon.es y TodosTusLibros) para carátula y sinopsis del editor.
- **Capítulos según el índice** del EPUB/PDF (antes cada archivo interno era un capítulo); varios capítulos cortos por llamada; capítulos largos por trozos.
- **3 llamadas a la IA en paralelo** (`AI_CONCURRENCY`) en resúmenes y personajes; Gemini con esfuerzo de razonamiento bajo.
- Máximo 3 intentos por capítulo y por fase (sin bucles infinitos), errores visibles en la ficha y la cola.
- **Redis con disco** y **retoma automática** de los análisis al arrancar el worker.
- Corregido: `_call_ai` devolvía `(texto, modelo)` y la sinopsis y la biografía por IA no se guardaban.

### 🖥️ Interfaz
- **Ajustes unificados** (botón con la inicial): cuenta y seguridad (Face ID, contraseña, 2FA, atajo) e IA, con **cerrar sesión**.
- **Cola de análisis**: una bola por fase (verde, naranja, gris), línea de detalle, modelo en uso y «última actividad hace X s». Las bolas también salen en las portadas.
- **Escucha**: play/pausa/parar en la cabecera (incluye el podcast), botón en cada apartado, **lectura continua** entre apartados, nuevas lecturas (biografía del autor y mapa mental) y estado por apartado.
- El diálogo con el libro usa los modelos reales de las claves guardadas.

### 📱 Atajo del iPhone
- Subir un PDF/EPUB compartiéndolo desde cualquier app (`POST /api/books/shortcut-upload`, clave personal). El atajo muestra el mensaje del servidor.

### 🐳 Despliegue
- `pull_policy: build` para reconstruir en cada redespliegue; `NGINX_PORT` configurable; versión `v2.11.0`.

## [2.10.x] - 2026-11 a 2026-12
- **Claves de acceso (Face ID / huella / PIN)** con WebAuthn, también en la pantalla del código.
- **Usuarios**: verificación del correo y recuperación de contraseña por enlace; 2FA solo con app autenticadora; correo por SMTP o servicio central.
- **Seguridad**: claves de IA cifradas y por usuario; se retira el endpoint de depuración; `SECRET_KEY` obligatoria.
- **Móvil**: zoom con la pinza y deslizar para actualizar; menú de usuario en la barra lateral y en la cabecera.
- Demo animada y sección «Sobre el autor» en el README.

## [2.0.2] - 2026-03-30

### ✨ Nuevas funcionalidades

#### 1. Guion del podcast visualmente mejorado
- **Detección automática de secciones:** Reconoce títulos como INTRODUCCIÓN, CAPÍTULO, PARTE, etc.
- **Formateo de diálogos:** Líneas con `-` o `•` se muestran en cursiva con marcador visual
- **Preguntas destacadas:** Líneas que terminan en `?` aparecen con fondo dorado y borde
- **Separación clara:** Cada sección tiene un título dorado con borde inferior
- **Resultado:** Guion más legible y atractivo, similar a un guion profesional

#### 2. Mapa mental interactivo con nodos colapsables
- **Click para expandir/colapsar:** Haz clic en ramas principales para mostrar/ocultar sus hijos
- **Animaciones suaves:** Transiciones fluidas al expandir/colapsar nodos
- **Modo pantalla completa:** Botón para ver el mapa en pantalla completa
- **Efectos visuales:** Glow en nodos principales, hover effects, gradiente de fondo
- **Botón "Centrar":** Resetea la vista a la posición inicial
- **Zoom mejorado:** Rango de 0.3x a 3x con cursor grab/grabbing
- **Indicadores:** Círculos pequeños muestran qué nodos tienen hijos colapsados

#### 3. TTS para descripción de personajes
- **Reproducción por personaje:** Botón ▶ en cada ficha para escuchar su descripción
- **Reproducir desde aquí:** Botón ⏯ para escuchar desde un personaje en adelante
- **Controles en header:** Botones de pausa ⏸ y stop ⏹ siempre visibles
- **Indicador visual:** La ficha del personaje siendo reproducido se resalta con borde dorado
- **Confirmación al detener:** Al hacer stop, pide confirmación para no perder el progreso
- **Persistencia:** Guarda posición en localStorage para continuar después
- **Contenido TTS:** Lee nombre, rol, descripción, personalidad, evolución, relaciones y momentos clave

#### 4. Exportar análisis completo a PDF
- **Botón en hero section:** Aparece cuando el análisis está completo (fase 3 terminada)
- **Contenido completo del PDF:**
  - Portada con título, autor y fecha de generación
  - Información general (ISBN, año, género, páginas, idioma)
  - Sinopsis completa
  - Biografía del autor
  - Bibliografía del autor (hasta 15 obras)
  - Resumen global del libro
  - Capítulos con resúmenes y eventos clave
  - Fichas completas de personajes con todas sus secciones
- **Formato profesional:** Diseño con colores dorados, tipografía clara, paginación automática
- **Descarga automática:** Genera y descarga el PDF con nombre `Titulo_del_libro_analisis.pdf`

### 🎨 Mejoras de UX

- **Guion podcast:** Mejor legibilidad con secciones, diálogos y preguntas diferenciadas
- **Mapa mental:** Más interactivo y explorable, menos abrumador con muchos nodos
- **TTS personajes:** Acceso rápido a descripción en audio sin navegar a otras pestañas
- **Export PDF:** Posibilidad de compartir o imprimir el análisis completo fácilmente

### 🔧 Cambios técnicos

- **BookPage.jsx:** +280 líneas (funciones TTS personajes + exportar PDF)
- **BookPage.css:** +130 líneas (estilos para TTS y PDF)
- **CharactersTab:** Completamente refactorizado con props TTS
- **MindMap.jsx:** Reescrito con estado colapsable y efectos visuales
- **PodcastTab:** Nueva lógica de procesamiento de script con detección de patrones
- **jsPDF:** Se carga dinámicamente desde CDN solo cuando se exporta

### 📦 Archivos modificados

```
frontend/src/pages/BookPage.jsx        (+280 líneas)
frontend/src/pages/BookPage.css        (+130 líneas)
frontend/src/components/MindMap.jsx    (+180 líneas)
```

**Total:** 3 archivos, ~590 líneas añadidas/modificadas

---

## [2.0.1] - 2026-03-30

### 🐛 Bugfixes

#### Portadas faltantes en Bibliografía de Autores
- **Problema:** En la página de Autores, los libros de la bibliografía no añadidos aparecían sin portada (placeholder), mientras que en "Otras obras del autor" sí tenían portada
- **Causa:** Al crear fichas shell desde la bibliografía, se ignoraban los metadatos `year`, `cover_url` y `synopsis` que ya venían de Google Books
- **Solución:** 
  - Ampliado `CreateShellRequest` para aceptar metadatos adicionales
  - Frontend pasa `year`, `cover_url` y `synopsis` al crear shells
  - Visualización de bibliografía muestra portadas antes de añadir el libro
- **Archivos modificados:** `books.py`, `api.js`, `AuthorsPage.jsx`
- **Resultado:** Consistencia total entre vista de Autores y vista de libro individual

### ✨ Mejoras menores
- Año de publicación visible en libros no añadidos de la bibliografía
- Sinopsis disponible desde la creación de la ficha shell
- Mejor UX: usuario ve portadas antes de añadir libros

---

## [2.0.0] - 2026-03-30

### 🎉 Simplificación mayor - Eliminación de overrides

**Breaking Changes:**
- Eliminada la carpeta `/overrides/` del sistema de despliegue
- Todos los archivos Python ahora se incluyen directamente en la imagen Docker
- Actualizaciones requieren "Pull and redeploy" en Portainer (2-3 min)

### ✨ Mejoras

#### Despliegue simplificado
- ✅ Solo se necesita crear `/volume1/docker/booktracker/data/`
- ✅ Sin necesidad de SCP manual de archivos
- ✅ Todo el código vive en el repositorio Git
- ✅ Proceso de setup reducido a un solo comando SSH

#### Docker & Portainer
- Eliminados 7 bind mounts individuales de archivos Python
- Optimizado `.dockerignore` para builds más rápidas
- Simplificado `docker-compose.yml` (48 líneas menos)
- Actualizaciones centralizadas: git push → Pull and redeploy

#### Documentación
- README.md completamente reescrito y simplificado
- Nueva guía de migración (MIGRATION.md) para usuarios existentes
- Eliminadas referencias obsoletas a overrides
- Comandos útiles actualizados

#### Scripts
- `setup.sh` simplificado (de 41 a 28 líneas)
- Eliminada lógica de copia de overrides
- Mejor manejo de errores

### 📦 Archivos modificados

```
docker-compose.yml      - Eliminados bind mounts de overrides
README.md               - Reescrito con nuevo flujo de trabajo
setup.sh                - Simplificado
.dockerignore           - Nuevo archivo para optimizar builds
MIGRATION.md            - Nueva guía de migración
```

### 📊 Estadísticas

- **Líneas eliminadas:** ~150 líneas de configuración y documentación
- **Pasos de despliegue:** De 4 pasos a 2 pasos
- **Archivos a gestionar manualmente:** De 7 a 0
- **Tiempo de setup inicial:** De ~10 min a ~3 min

### 🔄 Migración desde v1.x

Ver [MIGRATION.md](MIGRATION.md) para instrucciones detalladas.

**Resumen rápido:**
1. Backup de datos
2. Pull del repo actualizado
3. "Pull and redeploy" en Portainer
4. Opcional: borrar `/overrides/` del NAS

### ⚙️ Compatibilidad

- ✅ Bases de datos existentes (sin cambios en esquema)
- ✅ Archivos subidos (uploads, covers, audio)
- ✅ Variables de entorno (sin cambios)
- ✅ Configuración de Redis y Celery
- ✅ Todas las funcionalidades existentes

### 🐛 Fixes

- Corregida tabla de errores frecuentes en README
- Mejorados comandos de diagnóstico
- Actualizada arquitectura del sistema en documentación

---

## [1.x] - Versiones anteriores

Sistema funcional con arquitectura de overrides para hot-reload de código Python.
