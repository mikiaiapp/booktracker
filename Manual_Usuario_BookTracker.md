# 📚 Manual de Usuario: BookTracker

**Versión 2.11 · enero de 2027.** Este manual explica cómo se usa la aplicación. Para saber cómo funciona por dentro, consulta [`docs/FUNCIONAMIENTO.md`](docs/FUNCIONAMIENTO.md).

---

## 1. Qué hace BookTracker
BookTracker es tu biblioteca personal de libros en **PDF y EPUB**. Al subir un libro, la IA lo analiza y te deja:

1.  **La ficha:** título, autor, carátula y sinopsis.
2.  **Los capítulos**, cada uno con su resumen y sus hechos clave.
3.  **Los personajes**, con su psicología, evolución y relaciones.
4.  **Un ensayo global** y un **mapa mental** del libro.
5.  **Un podcast** de audio en el que dos voces comentan la obra.
6.  **Un diálogo** para preguntarle cosas al libro.
7.  **Escucha en voz alta** de casi todo lo anterior.

Cada usuario usa **sus propias claves de IA** (se guardan cifradas).

---

## 2. Instalación
### En un NAS o servidor (Portainer)
Crea un *stack* desde el repositorio de GitHub y define `SECRET_KEY` (obligatoria), `APP_URL`, `NGINX_PORT` (8080 por defecto) y el correo (`SMTP_*`). Detalle en el `README`.

### En Windows
1.  Instala **Docker Desktop**.
2.  Abre la carpeta del proyecto y haz doble clic en `BOOKTRACKER.bat`.
3.  El navegador se abrirá en `http://localhost:8081`. No cierres la ventana negra mientras uses la aplicación.

![Pantalla de Acceso](docs/images/login.png)

---

## 3. Primeros pasos
1.  **Regístrate** y verifica tu correo con el enlace que recibirás.
2.  Pulsa el botón con **tu inicial** (arriba a la derecha en el móvil; abajo a la izquierda en el ordenador). Se abre **Ajustes**.
3.  En la pestaña **Inteligencia artificial**, pega tu clave de **Google Gemini** (gratuita en [Google AI Studio](https://aistudio.google.com/)), de **Groq** o de **OpenAI**, y elige el **modelo predeterminado** (la lista muestra los modelos que tu proveedor ofrece de verdad). Para el audio hace falta una clave de **OpenAI**.
4.  Ya puedes subir tu primer libro.

### Ajustes
Todo está en un solo sitio:
*   **Cerrar sesión**, siempre visible arriba.
*   **Cuenta y seguridad:** **Face ID / huella** (entrar sin contraseña ni código), cambio de contraseña, verificación en dos pasos y el **atajo del iPhone**.
*   **Inteligencia artificial:** claves, modelo predeterminado, **voz** y **velocidad** de lectura.

---

## 4. Subir libros
*   Botón **Subir libro**: arrastra uno o **varios** archivos a la vez.
*   **Desde el iPhone**: con el atajo (Ajustes → *Atajo para iPhone / iPad*) subes un PDF o EPUB compartiéndolo desde cualquier app.
*   También puedes crear una **ficha sin archivo** y adjuntarlo después.

![Vista de la Biblioteca](docs/images/dashboard.png)

En la **Biblioteca** puedes buscar por título o autor y filtrar por estado de lectura (*Por leer, Leyendo, Leídos, Compartidos*) o por estado del análisis (*Analizados, A medias, Procesando*). El lápiz de cada portada permite cambiarla.

---

## 5. El análisis
Cada libro pasa por estas fases, **en orden y sin saltarse ninguna**:

| Fase | Qué hace |
|---|---|
| **1 · Ficha** | Título, autor, carátula y sinopsis (del propio archivo, de bibliotecas y tiendas online; si falta la sinopsis, la redacta la IA con el principio del libro) |
| **2 · Capítulos** | Divide el libro según su índice |
| **3 · Resúmenes** | Resume cada capítulo (varios a la vez, para ir más rápido) |
| **4 · Personajes** | Extrae los personajes y su ficha |
| **5 · Ensayo y mapa mental** | Ensayo global y mapa de ideas |
| **6 · Podcast** | Guion y audio con dos voces |
| **7 · Autor** | Biografía y bibliografía del autor (si el autor ya está en tu biblioteca, solo se actualiza la bibliografía) |

### La cola de análisis
Pulsa el botón de capas de la Biblioteca. Verás, para el libro que se está procesando:
*   **Seis bolas**, una por apartado del libro (Ficha, Capítulos, Personajes, Resumen global, Mapa mental, Podcast), como las pestañas: 🟢 hecha · 🟠 en curso o a medias · ⚪ sin empezar. Las mismas bolas aparecen en la portada de los libros que se están analizando o quedaron a medias.
*   Qué está haciendo **ahora** (por ejemplo, «Buscando el libro en Google Books…»), el modelo de IA que trabaja y **«última actividad hace X s»**. Si pasan más de 2 minutos sin novedades, te avisa en naranja.
*   Botones para **pausar**, **reanudar**, **quitar** un libro o **parar todo**.

Si la cuota de la IA se agota, el análisis **espera a que se renueve y continúa solo**. Si reinicias o actualizas la aplicación, **retoma los análisis en curso**. Un capítulo que no se puede resumir tras 3 intentos se marca como fallido (se ve en la ficha) y el análisis sigue.

![Ficha del Libro](docs/images/book_details.png)

> [!TIP]
> Cada pestaña del libro tiene una barra de fase con un botón para **rehacer** esa parte si no te convence.

---

## 6. La pantalla del libro
*   **Ficha:** sinopsis y biografía del autor.
*   **Capítulos:** lista o **línea de tiempo**, con el resumen y los hechos clave de cada uno.
*   **Personajes:** red interactiva; pulsa un círculo para ver su ficha (rol, personalidad, evolución, relaciones y citas).
*   **Resumen global** y **Mapa mental** (ramas que se expanden, pantalla completa).
*   **Podcast:** reproductor, guion y descarga del MP3.
*   **Diálogo:** pregunta al libro en cuatro modos (*Erudito, Escritor, Crítico, Para niños*) y con el modelo que elijas; puedes dictar con la voz.
*   **Referencias:** enlaces a Google, Wikipedia, Goodreads, Lecturalia y Amazon.

![Red de Personajes](docs/images/character_network.png)

En la cabecera puedes puntuar con estrellas, marcar el estado de lectura, **generar un PDF** del análisis, **compartirlo con amigos** y cambiar la carátula.

---

### Lectura sin spoilers, rehacer fases y avisos
- **Llevo leído hasta:** en la pestaña Capítulos elige hasta dónde has leído; el resto queda bloqueado (resúmenes, personajes, chat y audio) hasta que lo quites.
- **Rehacer una fase:** toca la bola de una fase en la cola o en la portada; se rehace ese apartado y los siguientes (gasta cuota de IA, te lo avisa).
- **Subir un libro repetido:** la app te avisa antes de gastar cuota y te deja subirlo igualmente.
- **Avisos:** la campana muestra los avisos; en Mi perfil → Avisos eliges qué eventos avisan y por dónde: la campana, tu propio bot de Telegram (la pantalla explica cómo crearlo con @BotFather y obtener el token y el chat_id) o un webhook.

## 7. Escuchar el libro
Casi todo se puede escuchar en voz alta (hace falta clave de Gemini —voces gratuitas con los límites de Google— o de OpenAI —de pago—; el audio se guarda para no volver a generarlo).

*   **Voz y velocidad:** en *Ajustes → Inteligencia artificial* eliges entre 16 voces de Gemini y 6 de OpenAI; pulsa una para oír una muestra. Si Google agota la cuota gratuita del día, verás un aviso: prueba más tarde o usa una voz de OpenAI.
*   **En cada apartado** hay un botón **Escuchar**: sinopsis, biografía del autor, cada capítulo, cada personaje, resumen global, mapa mental y podcast. Mientras suena aparecen **Pausar** y **Parar**.
*   **En la cabecera del libro** están siempre **play/pausa** y **parar**: controlan lo que suene, también el podcast, aunque cambies de pestaña. Si no suena nada, **play** reanuda lo último o empieza el apartado que estás viendo. Al lado se muestra qué está sonando.
*   **Seguir:** con la casilla activada, al acabar un apartado pasa al siguiente: *Sinopsis → Autor → Capítulos → Personajes → Resumen global → Mapa mental*. Los capítulos y los personajes avanzan de uno en uno automáticamente.
*   **Se recuerda por dónde ibas**, también en otro dispositivo. **Parar** borra la posición.
*   En el móvil sigue sonando con la pantalla bloqueada y puedes usar los controles del sistema.

---

- **Más control:** botones −15 s/+15 s, velocidad, temporizador de apagado, ↻ Audio (regenera) y cola con ＋ en capítulos y personajes.

## 8. Autores y amigos
*   **Autores:** biografía, bibliografía **sin duplicados** (una sola entrada por obra aunque haya nuevas ediciones o traducciones) con carátulas y sinopsis, y cada obra marcada como **analizada**, **en análisis**, **sin analizar** o **fuera de tu biblioteca** (puedes **añadir** un libro a tu biblioteca), y herramientas para **fusionar** autores o quitar duplicados.
*   Las antologías, packs y obras que no son del autor aparecen aparte, en **Otros idiomas, ediciones modernas y antologías**, y no cuentan. En el móvil, al final de la ficha está el botón **Volver a Autores**.
*   **Amigos:** busca usuarios, invítalos y **comparte** libros. Los compartidos aparecen en la Biblioteca como *Compartido* (solo lectura); si quien escucha no tiene clave de OpenAI, el audio usa la del propietario.

---

## 9. Solución de problemas
*   **El análisis se detiene:** puede ser la cuota de la IA; la cola lo indica y reintenta sola. Si la cola muestra un error en una fase, se queda ahí hasta que se resuelva (clave sin saldo, modelo no disponible…).
*   **Falta la sinopsis o la carátula:** se buscan en varias fuentes; si no aparecen, usa el lápiz de la portada o *rehacer* la fase 1.
*   **No hay audio:** comprueba que tienes una clave de **OpenAI** en Ajustes.
*   **Un capítulo sale «fallido»:** usa *Resumir* en ese capítulo para reintentarlo.
*   **La app del móvil se ve antigua tras una actualización:** recárgala para que no use la versión en caché.

---
*Manual de BookTracker v2.11 — enero de 2027.*
