# 📚 BookTracker

> Tu biblioteca personal inteligente. Organiza tus libros, genera resúmenes con IA, analiza personajes, crea podcasts y **charla directamente con tus lecturas**.

<p align="center">
  <picture>
    <source media="(min-width: 900px)" srcset="docs/demo/booktracker_pc.gif" />
    <img src="docs/demo/booktracker_m.gif" width="300" alt="Demostración animada de BookTracker con La novia gitana: ficha, capítulos, personajes, resumen, mapa mental, podcast, diálogo y referencias" />
  </picture>
  <br /><sub>Demostración con datos de ejemplo («La novia gitana»): paseo por todas las fases del desplegable del libro.</sub>
</p>

---

## 📚 Documentación Oficial
Accede a las guías completas para sacar el máximo partido a BookTracker:

*   📖 **[Manual de Usuario Interactivo (Markdown)](Manual_Usuario_BookTracker.md)** - Ideal para leer directamente en GitHub.
*   📄 **[Manual para Imprimir / PDF (HTML)](Manual_Usuario.html)** - Abre este archivo y pulsa "Guardar como PDF".
*   🛠️ **[Funcionamiento completo (referencia técnica)](docs/FUNCIONAMIENTO.md)** - Arquitectura, las 7 fases del análisis, escucha en voz alta, datos, variables y las 79 rutas del servidor.
*   🧰 **[Guía de desarrollo](docs/DESARROLLO.md)** y **[AGENTS.md](AGENTS.md)** - cómo probar, desplegar y documentar (para personas y asistentes de IA).
*   🕘 **[Historial de cambios](CHANGELOG.md)**. Los demás `.md` de la raíz (`ESTADO_*`, `MEJORAS_UX_*`, `EXECUTIVE_SUMMARY`, `CHECKLIST`…) son históricos.

---

## 🌟 Bloque 1: Características Premium
BookTracker no es solo un organizador, es una herramienta de análisis literario profundo:

*   **⚡ Biblioteca Inteligente:** Sube PDF/EPUB y deja que la IA identifique metadatos, sinopsis y portadas automáticamente.
*   **📑 Línea de Tiempo Interactiva:** Visualiza los hitos clave de la trama capítulo a capítulo en una línea de tiempo moderna.
*   **👤 Red de Personajes:** Explora las relaciones entre protagonistas con un gráfico interactivo y un panel de detalles detallado (psicología, rol y evolución).
*   **🗺️ Mapa Mental Premium:** Navega por las ideas principales del libro con un mapa de nodos animado y expandible.
*   **🧠 Resumen Global:** Ensayos generados por IA que capturan la esencia, el estilo y el mensaje del autor.
*   **🎙️ Podcast Automático:** Genera un guión y un episodio de audio (TTS) para "escuchar" el análisis de tu libro.
*   **🗣️ Voces de Gemini (gratis con tu clave) y OpenAI**, con selector de voz y velocidad en Ajustes.
*   **🔊 Escucha en voz alta:** sinopsis, biografía del autor, cada capítulo, cada personaje, el resumen global y el mapa mental, con **play/pausa/parar en la cabecera**, lectura continua entre apartados y reanudación por donde ibas (también con la pantalla bloqueada).
*   **📊 Cola con seguimiento:** una bola por apartado del libro, igual que sus pestañas (🟢 hecha, 🟠 en curso, ⚪ sin empezar), qué está haciendo en cada momento y reanudación automática tras reiniciar o quedarse sin cuota.
*   **💬 Diálogo Literario:** Haz preguntas difíciles a tus libros. La IA responderá basándose estrictamente en el contenido de la obra y **cita el pasaje y el capítulo** del texto.
*   **🛡️ Lectura sin spoilers:** marca hasta qué capítulo llevas y resúmenes, personajes, chat y audio solo usan lo leído.
*   **🎧 Reproductor con más control:** ±15 s, velocidad, temporizador de apagado, cola mixta y regenerar audio.
*   **🔁 Rehacer una fase** tocando su bola, **detección de duplicados** al subir y **avisos propios** (campana, Telegram con tu propio bot y webhook opcional).

---

## 🔑 Configuración de las "Llaves" de IA
Para que BookTracker pueda "leer" y "pensar", necesita una llave de acceso:
1.  Entra en la aplicación y **regístrate**.
2.  Haz clic en tu inicial (**Ajustes**) → pestaña **Inteligencia artificial**.
3.  Introduce una clave de **Google Gemini** (recomendado por su gran ventana de contexto) o **Groq**.
    Cada usuario usa **sus propias claves** (Ajustes → *Inteligencia artificial*): se guardan cifradas y nunca se devuelven completas. Solo en un libro compartido, el audio puede generarse con la clave de OpenAI del propietario del libro si quien lo escucha no tiene la suya; nunca se usan las claves del servidor ni las de otros usuarios.
4.  **Elige el modelo predeterminado** en esa misma pantalla: la lista sale de los modelos que tu proveedor ofrece de verdad con tu clave. Ese modelo se usa para **todo el análisis**; si falla o se agota su cuota, la app prueba los demás modelos de los proveedores cuya clave hayas guardado.
5.  ¡Listo! Ya puedes subir tu primer libro.

### Cómo analiza un libro (6 fases + autor)
En la cola y en las portadas de los libros en proceso, **una bola por apartado** (Ficha, Capítulos, Personajes, Resumen, Mapa, Podcast): 🟢 verde = hecha, 🟠 naranja = en curso o a medias, ⚪ gris claro = sin empezar.

1. **Identificación:** título, autor, carátula y sinopsis (del propio EPUB/PDF, de Open Library y Google Books, y de tiendas online —Amazon.es y TodosTusLibros, que dan la carátula en alta resolución y la sinopsis del editor—; si aun así falta la sinopsis, la redacta la IA con el texto del libro). Las tiendas limitan las consultas automáticas: si no responden, el análisis continúa sin ellas. Cada dato se guarda en cuanto se obtiene. **Cada fase solo se da por terminada cuando lo está de verdad** y no se pasa a la siguiente antes: la fase 1 no acaba sin sinopsis (tiendas online o, si no, redactada con el principio del libro); la 3, sin todos los capítulos resumidos o marcados como fallidos. Al final, una fase 7 prepara la **biografía y la bibliografía del autor** (si el autor ya está en la biblioteca, la biografía se reutiliza y solo se actualiza la bibliografía).
2. **Estructura:** capítulos según el índice del libro (los archivos internos del EPUB que no son capítulos se unen al anterior).
3. **Resúmenes:** varias llamadas a la IA **en paralelo** (3 a la vez; `AI_CONCURRENCY` en las variables del stack) y varios capítulos cortos por llamada; los largos se dividen según el contexto del modelo. Un capítulo que falla 3 veces se marca como fallido y el análisis continúa (se ve en la ficha).
4. **Personajes**, 5. **Ensayo y mapa mental**, 6. **Podcast**.

Si la cuota de la IA se agota, el análisis espera a que se renueve y sigue solo. La cola de Redis se guarda en disco (`data/redis`): si reinicias o redespliegas, **los análisis en curso se retoman** donde estaban.

> **Ajustes:** el botón con tu inicial (arriba a la derecha en el móvil, abajo a la izquierda en el ordenador) abre **Ajustes**, con todo en un sitio: cerrar sesión, **Face ID / huella**, contraseña, verificación en dos pasos, atajo del iPhone e **Inteligencia artificial** (claves, modelo predeterminado y voz del podcast).

> **En el móvil** el menú de usuario es el icono de la cabecera, y puedes ampliar con la pinza y deslizar hacia abajo desde arriba para actualizar.

---

## ☁️ Bloque 2: Instalación en NAS / Servidor (Vía Portainer)
*Ideal para tener la app encendida 24/7 en tu servidor doméstico.*

1.  **Abre Portainer** → **Stacks** → **Add stack**.
2.  **Nombre:** `booktracker`.
3.  **Repository URL:** Pega la URL de este proyecto de GitHub.
4.  **Compose path:** `docker-compose.yml`.
5.  **Variables de Entorno (Crucial):** Añade estas como mínimo (el detalle está en «Cuentas de usuario y envío de correo»):
    *   `NGINX_PORT`: El puerto para entrar (por defecto `8080`; ej.: `8081`).
    *   `SECRET_KEY`: Una clave aleatoria larga (**obligatoria**: sin ella la aplicación no arranca).
    *   `APP_URL`: La dirección pública de la app, con `https://` (se usa en los enlaces de los correos).
    *   El correo, para que los usuarios nuevos puedan verificar su cuenta: `SMTP_*` o `CENTRAL_EMAIL_*`.
6.  Pulsa **Deploy the stack**.

---

## 👤 Cuentas de usuario y envío de correo

**Cómo funcionan las cuentas**
*   **Registro con verificación del correo:** al crear la cuenta se envía un enlace de activación; hasta que se pulsa, no se puede entrar. Si no llega, se puede reenviar desde la pantalla de acceso.
*   **Doble factor con app autenticadora (TOTP)** (Google Authenticator, Authy, 1Password…): se activa desde el perfil, una vez dentro.
*   **Claves de acceso (Face ID / huella):** además de la contraseña y el código del autenticador, cada usuario puede **entrar con Face ID, huella o el PIN de su dispositivo, sin usuario, contraseña ni código** (WebAuthn; la verificación del dispositivo cuenta como los dos factores). Se activa una vez: en la pantalla del código del autenticador hay un interruptor *«Entrar con Face ID / huella la próxima vez»* (activado por defecto), y también con el interruptor *«Face ID / huella en este dispositivo»* del perfil. El dispositivo se registra solo con su nombre (p. ej. «iPhone · Safari»). En el acceso hay un botón *«Entrar con Face ID / huella»*: **en color** si el dispositivo ya lo tiene activado (y entonces se pide solo al abrir; iOS puede pedir antes confirmar «Usar llave de acceso») y **atenuado y sin función** si no. Requiere **https** (o `localhost`); el dominio sale de `APP_URL` y, si hace falta, se fija con `WEBAUTHN_RP_ID` y `WEBAUTHN_ORIGIN`. Si cambias de dominio, las claves ya creadas dejan de valer (la contraseña y el 2FA siguen funcionando). La tabla `passkeys` se crea sola al arrancar.
*   **Recuperar la contraseña** por correo: se envía un enlace válido durante 1 hora.

Para que todo esto funcione, **la aplicación necesita poder enviar correo**. Sin configurarlo, los mensajes no se envían (se escriben en el registro del contenedor) y los usuarios nuevos no podrán verificar su cuenta. Hay **dos formas** de configurarlo; elige una.

| Variable | ¿Obligatoria? | Descripción |
|---|---|---|
| `SECRET_KEY` | **Sí** | Clave con la que se firman las sesiones. Larga y aleatoria (64 caracteres o más, por ejemplo `openssl rand -hex 48`). **Sin ella la aplicación no arranca.** Si la cambias, todos tendrán que volver a iniciar sesión. También cifra las claves de IA de los usuarios en la base de datos (AES-256-GCM): si la cambias, las sesiones se cierran y cada usuario tendrá que volver a introducir sus claves. |
| `APP_URL` | Recomendada | Dirección pública de la app con protocolo, por ejemplo `https://libros.tudominio.com`. Se usa en los enlaces de los correos. |
| `WEBAUTHN_RP_ID`, `WEBAUTHN_ORIGIN` | Opcionales | Dominio y origen de las claves de acceso (Face ID / huella). Por defecto salen de `APP_URL`. |

**Opción A · No tengo un gestor de correo propio → usa un servidor SMTP.** Es la más sencilla: pon los datos de tu proveedor (Gmail, el correo de tu dominio, Brevo, etc.).

| Variable | Descripción |
|---|---|
| `SMTP_HOST` | Servidor SMTP, por ejemplo `smtp.gmail.com`. **Con ella se activa el envío.** |
| `SMTP_PORT` | Puerto (por defecto `587`; el `465` usa TLS directo). |
| `SMTP_SECURE` | `true` fuerza TLS directo; por defecto solo en el puerto `465` (en el `587` se usa STARTTLS). |
| `SMTP_USER` / `SMTP_PASS` | Usuario y contraseña, si el servidor exige autenticación. En Gmail hay que usar una **contraseña de aplicación** (requiere tener activada la verificación en dos pasos), no la contraseña normal de la cuenta. |
| `SMTP_FROM` | Dirección del remitente (por defecto, `SMTP_USER`). |

**Opción B · Ya tengo un gestor de correo → BookTracker le delega el envío.** Si ya dispones de un servicio propio que centraliza el correo de tus aplicaciones, indica su dirección y su clave. Debe aceptar `POST <URL>/send` con un JSON `{ "to", "subject", "text", "html", "key", "fromName" }` y responder `{ "success": true }`.

| Variable | Descripción |
|---|---|
| `CENTRAL_EMAIL_URL` | Dirección del servicio de correo (por ejemplo, `http://mi-servicio:3001`). |
| `CENTRAL_EMAIL_KEY` | Clave que se envía en el campo `key` para autorizar el envío. Trátala como una contraseña: larga, aleatoria y distinta en cada instalación. |

Si defines **las dos**, tiene prioridad la opción B.

> **Actualizar desde una versión anterior:** los usuarios que ya existían quedan marcados como verificados automáticamente, así que nadie se queda sin acceso. El 2FA por código al correo se ha retirado: solo se ofrece la app autenticadora.

> [!IMPORTANT]
> **Seguridad.** No subas nunca un `.env` con valores reales a Git: define las claves en las variables del stack. Si alguna vez publicaste una clave por error, **cámbiala**: borrarla del repositorio no basta, porque queda en el historial.

---

## 💻 Bloque 3: Instalación en Windows (PC Personal)
*La forma más rápida de probar la app en tu propio ordenador.*

### 1 — Preparar el terreno
1.  Instala **[Docker Desktop](https://www.docker.com/products/docker-desktop/)**.
2.  Ábrelo y espera a que el icono de la ballena esté en verde.

### 2 — Lanzar BookTracker
1.  Descarga este proyecto (Botón **Code** → **Download ZIP**) y descomprímelo.
2.  Haz doble clic en **`BOOKTRACKER.bat`**.
3.  **No cierres la ventana negra.** El navegador se abrirá solo en unos segundos.

### 3 — Notas de Windows
*   Para **apagarlo**: Cierra la ventana negra o dale a "Stop" en Docker Desktop.
*   Para **encenderlo**: Solo vuelve a ejecutar `BOOKTRACKER.bat`. No pierdes tus datos.
*   Si quieres usar correo en Windows, renombra `.env.example` a `.env` y rellena los datos.

---
*Desarrollado con ❤️ para amantes de la lectura y la tecnología.*
<!-- Last Sync: 2026-04-27 17:01:00 -->

---

## 👤 Sobre el autor

Soy **Miguel Ángel Fernández**, Director Financiero (CFO) con más de 20 años en la alta dirección de empresas industriales. Combino la visión estratégica de las finanzas —tesorería, financiación, presupuestos y reporting— con el desarrollo de software y la inteligencia artificial aplicada a la gestión. Estas aplicaciones nacen para resolver necesidades reales de mi día a día y las comparto como código abierto.

🌐 **Web:** [mafede.i234.me](https://mafede.i234.me/) · 💼 **LinkedIn:** [linkedin.com/in/miguelangelfernandezdelgado](https://www.linkedin.com/in/miguelangelfernandezdelgado/)
