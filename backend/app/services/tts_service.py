"""
Servicio de voz (TTS) de BookTracker: lecturas, sinopsis, capítulos y podcast.

Tres motores, elegidos por la VOZ que el usuario marca en Ajustes:
  · Microsoft (Edge, gratis y sin clave ni cuota): 3 voces en español de España. Es también la reserva automática cuando la
    cuota de Gemini u OpenAI se agota, o cuando el usuario no tiene ninguna clave.
  · Gemini (gratis con la clave de Gemini del usuario, con los límites de su capa gratuita): voces naturales; el podcast usa
    dos voces a la vez (ANA y CARLOS).
  · OpenAI (de pago, modelo tts-1).
La velocidad no se toca en el servidor: la aplica el reproductor (playbackRate).
"""
import os
import re
import asyncio
import base64
import shutil
import subprocess
import tempfile
import time
from typing import List, Tuple, Optional
import httpx
from app.core.config import settings

# Voces de OpenAI y de Gemini (nombre -> (género, descripción)). El motor sale del nombre de la voz.
OPENAI_VOICES = {"alloy", "echo", "fable", "onyx", "nova", "shimmer"}
GEMINI_VOICES = {
    "Kore": ("f", "Firme y clara"), "Zephyr": ("f", "Brillante"), "Leda": ("f", "Juvenil"),
    "Aoede": ("f", "Ligera y fresca"), "Callirrhoe": ("f", "Tranquila"), "Despina": ("f", "Suave"),
    "Erinome": ("f", "Clara y precisa"), "Sulafat": ("f", "Cálida"), "Gacrux": ("f", "Madura"),
    "Puck": ("m", "Animada"), "Charon": ("m", "Informativa"), "Fenrir": ("m", "Entusiasta"),
    "Orus": ("m", "Firme"), "Algieba": ("m", "Suave"), "Achird": ("m", "Amistosa"),
    "Sadaltager": ("m", "Experta"),
}
# Voces neuronales de Microsoft (servicio de lectura de Edge, sin clave): nombre -> (género, descripción)
EDGE_VOICES = {
    "es-ES-ElviraNeural": ("f", "Clara y natural"),
    "es-ES-XimenaNeural": ("f", "Cálida"),
    "es-ES-AlvaroNeural": ("m", "Grave y pausada"),
}
DEFAULT_EDGE_VOICE = "es-ES-ElviraNeural"
DEFAULT_GEMINI_VOICE = "Kore"
DEFAULT_OPENAI_VOICE = "nova"
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_TTS_FALLBACK_MODEL = "gemini-2.5-flash-preview-tts"


class TTSQuotaError(RuntimeError):
    """La cuota de voz del proveedor está agotada (habitual en la capa gratuita de Gemini)."""


def engine_for(voice: str) -> str:
    if voice in EDGE_VOICES:
        return "edge"
    return "gemini" if voice in GEMINI_VOICES else "openai"


_OPENAI_FEMENINAS = {"nova", "shimmer", "alloy"}


def edge_fallback_voice(voice: Optional[str]) -> str:
    """Voz de Microsoft equivalente (mismo género) a una de Gemini u OpenAI."""
    if voice in EDGE_VOICES:
        return voice
    if voice in GEMINI_VOICES:
        return "es-ES-ElviraNeural" if GEMINI_VOICES[voice][0] == "f" else "es-ES-AlvaroNeural"
    return "es-ES-ElviraNeural" if (voice in _OPENAI_FEMENINAS or voice is None) else "es-ES-AlvaroNeural"


# Cuota de voz agotada: mientras dure el bloqueo no se insiste con ese motor (se usa la voz de Microsoft)
_TTS_BLOCK: dict = {}
TTS_BLOCK_SECONDS = 1800


def tts_block(engine: str, seconds: int = TTS_BLOCK_SECONDS):
    _TTS_BLOCK[engine] = time.time() + seconds


def tts_blocked_until(engine: str) -> float:
    t = _TTS_BLOCK.get(engine, 0)
    return t if t > time.time() else 0.0


def _clean_key(k) -> str:
    return str(k or "").strip().strip('"').strip("'")


def resolve_voice(voice: Optional[str], have_gemini: bool, have_openai: bool) -> str:
    """La voz elegida si su motor tiene clave; si no, la del otro motor con clave; y sin ninguna clave, la de Microsoft."""
    v = voice if (voice in GEMINI_VOICES or voice in OPENAI_VOICES or voice in EDGE_VOICES) else DEFAULT_OPENAI_VOICE
    eng = engine_for(v)
    if eng == "edge":
        return v
    have = {"gemini": have_gemini, "openai": have_openai}
    if have[eng]:
        return v
    otro = "openai" if eng == "gemini" else "gemini"
    if have[otro]:
        return DEFAULT_OPENAI_VOICE if otro == "openai" else DEFAULT_GEMINI_VOICE
    return edge_fallback_voice(v)   # sin ninguna clave: voz de Microsoft, que no necesita


# ── Gemini TTS ────────────────────────────────────────────────────────────────

_GEMINI_MODEL_CACHE = {"model": None, "ts": 0.0, "key": ""}


async def _gemini_tts_model(client: httpx.AsyncClient, key: str) -> str:
    """Modelo de voz de Gemini disponible para esta clave (se pregunta a la API; caché de 24 h)."""
    c = _GEMINI_MODEL_CACHE
    if c["model"] and c["key"] == key and time.time() - c["ts"] < 86400:
        return c["model"]
    model = GEMINI_TTS_FALLBACK_MODEL
    try:
        r = await client.get(f"{GEMINI_BASE}/models", params={"pageSize": 200}, headers={"x-goog-api-key": key})
        if r.status_code == 200:
            names = [m["name"].replace("models/", "") for m in r.json().get("models", [])
                     if "tts" in m.get("name", "") and "generateContent" in (m.get("supportedGenerationMethods") or [])]
            # preferencia: flash (más rápido y con mejor cuota) sobre pro; estables sobre preview
            names.sort(key=lambda n: (("flash" not in n), ("preview" in n), n))
            if names:
                model = names[0]
    except Exception as e:
        print(f"[TTS] No se pudo listar los modelos de voz de Gemini: {e}")
    c.update({"model": model, "ts": time.time(), "key": key})
    return model


def _pcm_rate(mime: str) -> int:
    m = re.search(r"rate=(\d+)", mime or "")
    return int(m.group(1)) if m else 24000


async def _gemini_pcm(client: httpx.AsyncClient, key: str, model: str, text: str, speech_config: dict) -> Tuple[bytes, int]:
    """Una petición de voz a Gemini. Devuelve (audio PCM 16 bits mono, frecuencia)."""
    body = {
        "contents": [{"parts": [{"text": text}]}],
        "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": speech_config},
    }
    last = ""
    for intento in range(3):
        r = await client.post(f"{GEMINI_BASE}/models/{model}:generateContent", json=body,
                              headers={"x-goog-api-key": key, "Content-Type": "application/json"})
        if r.status_code == 429 or (r.status_code in (500, 503) and intento < 2):
            last = r.text[:300]
            if r.status_code == 429 and ("per day" in last.lower() or "daily" in last.lower() or "quota" in last.lower() and intento >= 1):
                raise TTSQuotaError("Se ha agotado la cuota gratuita de voz de Gemini. Vuelve a intentarlo más tarde o elige una voz de OpenAI.")
            await asyncio.sleep(8 * (intento + 1))
            continue
        if r.status_code != 200:
            raise RuntimeError(f"Gemini TTS HTTP {r.status_code}: {r.text[:300]}")
        data = r.json()
        for part in (data.get("candidates") or [{}])[0].get("content", {}).get("parts", []):
            inline = part.get("inlineData") or part.get("inline_data")
            if inline and inline.get("data"):
                return base64.b64decode(inline["data"]), _pcm_rate(inline.get("mimeType") or inline.get("mime_type"))
        raise RuntimeError("Gemini TTS no devolvió audio (respuesta sin datos).")
    raise TTSQuotaError("Gemini TTS está saturado o sin cuota ahora mismo. " + last[:120])


def pcm_to_mp3(pcm: bytes, rate: int = 24000) -> bytes:
    """PCM 16 bits mono -> MP3 (con `lameenc`; si no está, con `ffmpeg`)."""
    try:
        import lameenc
        enc = lameenc.Encoder()
        enc.set_bit_rate(64)
        enc.set_in_sample_rate(rate)
        enc.set_channels(1)
        enc.set_quality(2)
        return bytes(enc.encode(pcm) + enc.flush())
    except ImportError:
        pass
    ff = shutil.which("ffmpeg")
    if not ff:
        raise RuntimeError("Falta `lameenc` (o `ffmpeg`) para convertir la voz de Gemini a MP3.")
    r = subprocess.run([ff, "-loglevel", "error", "-f", "s16le", "-ar", str(rate), "-ac", "1", "-i", "-", "-b:a", "64k", "-f", "mp3", "-"],
                       input=pcm, capture_output=True, timeout=300)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg falló: {r.stderr.decode(errors='ignore')[:200]}")
    return r.stdout


GEMINI_TROZO = 1500      # caracteres por petición: más trozos pequeños en paralelo arrancan antes que uno grande
GEMINI_PARALELO = 4
OPENAI_PARALELO = 4


async def synthesize_gemini_text(text: str, output_path: str, api_key: str, voice: str = DEFAULT_GEMINI_VOICE):
    """Lee un texto con una voz de Gemini y lo guarda como MP3 (por trozos si es largo)."""
    key = _clean_key(api_key)
    if not key:
        raise ValueError("Se requiere una API Key de Gemini para generar el audio con voces de Gemini.")
    speech = {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}
    rate = 24000
    sem = asyncio.Semaphore(GEMINI_PARALELO)
    async with httpx.AsyncClient(timeout=180) as client:
        model = await _gemini_tts_model(client, key)

        async def una(chunk):
            async with sem:
                return await _gemini_pcm(client, key, model, chunk, speech)

        # Trozos en paralelo (el orden se conserva): el tiempo total es el del trozo más lento, no la suma
        partes = await asyncio.gather(*[una(c) for c in split_text_to_chunks(text, GEMINI_TROZO)])
    pcm_total = b"".join(p for p, _r in partes)
    if partes:
        rate = partes[0][1]
    if len(pcm_total) < 2000:
        raise RuntimeError("Audio de Gemini inválido o vacío.")
    mp3 = pcm_to_mp3(pcm_total, rate)
    with open(output_path, "wb") as f:
        f.write(mp3)


async def synthesize_edge_text(text: str, output_path: str, voice: str = DEFAULT_EDGE_VOICE):
    """Lee un texto con una voz neuronal de Microsoft (sin clave) y lo guarda como MP3, por trozos en paralelo."""
    try:
        import edge_tts
    except ImportError:
        raise RuntimeError("Falta la librería edge-tts en el servidor.")
    voice = voice if voice in EDGE_VOICES else DEFAULT_EDGE_VOICE
    sem = asyncio.Semaphore(3)

    async def una(chunk):
        async with sem:
            for intento in range(3):
                try:
                    buf = b""
                    async for ev in edge_tts.Communicate(chunk, voice).stream():
                        if ev.get("type") == "audio":
                            buf += ev["data"]
                    if buf:
                        return buf
                except Exception as e:
                    print(f"[TTS] Microsoft: intento {intento + 1}/3: {e}")
                await asyncio.sleep(2 * (intento + 1))
            raise RuntimeError("La voz de Microsoft no respondió.")

    partes = await asyncio.gather(*[una(c) for c in split_text_to_chunks(text, 2500)])
    data = b"".join(partes)
    if len(data) < 1000:
        raise RuntimeError("Audio de Microsoft inválido o vacío.")
    with open(output_path, "wb") as f:
        f.write(data)


async def synthesize_podcast_edge(lines: List[Tuple[str, str]], output_path: str, user_voice: Optional[str] = None):
    """Podcast con dos voces de Microsoft: ANA (femenina) y CARLOS (masculina)."""
    import edge_tts
    ana = "es-ES-ElviraNeural"
    carlos = "es-ES-AlvaroNeural"
    sem = asyncio.Semaphore(3)
    canon = {"ANA": ana, "HOST1": ana, "SPEAKER1": ana}

    async def una(speaker, text):
        v = canon.get(speaker, carlos)
        async with sem:
            for intento in range(3):
                try:
                    buf = b""
                    async for ev in edge_tts.Communicate(text[:2500], v).stream():
                        if ev.get("type") == "audio":
                            buf += ev["data"]
                    if buf:
                        return buf
                except Exception as e:
                    print(f"[TTS] Microsoft (podcast): {e}")
                await asyncio.sleep(2)
            return b""

    partes = await asyncio.gather(*[una(sp, tx) for sp, tx in lines])
    data = b"".join(partes)
    if len(data) < 1000:
        raise RuntimeError("Audio de podcast de Microsoft inválido o vacío.")
    with open(output_path, "wb") as f:
        f.write(data)


def podcast_voices(user_voice: Optional[str]) -> Tuple[str, str]:
    """Voces de ANA (femenina) y CARLOS (masculina): las del usuario si encajan, y si no las de por defecto."""
    ana, carlos = "Kore", "Puck"
    if user_voice in GEMINI_VOICES:
        if GEMINI_VOICES[user_voice][0] == "f":
            ana = user_voice
        else:
            carlos = user_voice
    return ana, carlos


async def synthesize_podcast_gemini(lines: List[Tuple[str, str]], output_path: str, api_key: str, user_voice: Optional[str] = None):
    """Podcast con dos voces a la vez (multi-hablante de Gemini), por bloques de ~2800 caracteres."""
    key = _clean_key(api_key)
    ana, carlos = podcast_voices(user_voice)
    speech = {"multiSpeakerVoiceConfig": {"speakerVoiceConfigs": [
        {"speaker": "ANA", "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": ana}}},
        {"speaker": "CARLOS", "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": carlos}}},
    ]}}
    canon = {"ANA": "ANA", "HOST1": "ANA", "SPEAKER1": "ANA"}
    blocks, cur = [], ""
    for speaker, text in lines:
        linea = f"{canon.get(speaker, 'CARLOS')}: {text}\n"
        if cur and len(cur) + len(linea) > 2800:
            blocks.append(cur)
            cur = ""
        cur += linea
    if cur:
        blocks.append(cur)
    pcm_total, rate = b"", 24000
    async with httpx.AsyncClient(timeout=240) as client:
        model = await _gemini_tts_model(client, key)
        for b in blocks:
            pcm, rate = await _gemini_pcm(client, key, model, b, speech)
            pcm_total += pcm
    if len(pcm_total) < 2000:
        raise RuntimeError("Audio del podcast de Gemini inválido o vacío.")
    with open(output_path, "wb") as f:
        f.write(pcm_to_mp3(pcm_total, rate))


async def synthesize_podcast(script: str, output_path: str, api_keys: dict = None):
    """Parse script and generate multi-voice audio."""
    lines = parse_script(script)
    if not lines:
        raise ValueError("Empty or unparseable podcast script")

    keys = api_keys or {}
    openai_key, gemini_key = _clean_key(keys.get("openai")), _clean_key(keys.get("gemini"))
    voice = resolve_voice(keys.get("tts_voice"), bool(gemini_key), bool(openai_key))
    eng = engine_for(voice)
    if eng != "edge" and tts_blocked_until(eng):
        eng = "edge"
    if eng == "gemini":
        try:
            await synthesize_podcast_gemini(lines, output_path, gemini_key, voice)
            return
        except TTSQuotaError:
            tts_block("gemini")
            print("[TTS] Cuota de Gemini agotada: podcast con las voces de Microsoft")
            eng = "edge"
    if eng == "edge":
        await synthesize_podcast_edge(lines, output_path, voice)
        return
    if not openai_key:
        raise ValueError("Se requiere una clave de Gemini o de OpenAI para generar el audio del podcast.")
    await synthesize_openai(lines, output_path, openai_key)


def parse_script(script: str) -> List[Tuple[str, str]]:
    """Parse 'SPEAKER: text' lines into (speaker, text) tuples."""
    lines = []
    for line in script.split("\n"):
        line = line.strip()
        if not line:
            continue
        match = re.match(r"^(ANA|CARLOS|HOST1|HOST2|SPEAKER1|SPEAKER2)[:\s]+(.+)", line, re.IGNORECASE)
        if match:
            speaker = match.group(1).upper()
            text = match.group(2).strip()
            if text:
                lines.append((speaker, text))
    return lines


async def synthesize_openai(lines: List[Tuple[str, str]], output_path: str, api_key: str):
    """Use OpenAI TTS API with tts-1 (cheapest model)."""
    from openai import AsyncOpenAI
    import struct

    client = AsyncOpenAI(api_key=api_key)

    # Voice mapping: ANA = shimmer (female), CARLOS = echo (male)
    voice_map = {
        "ANA": "shimmer",
        "HOST1": "shimmer",
        "SPEAKER1": "shimmer",
    }

    audio_chunks = []
    for speaker, text in lines:
        voice = voice_map.get(speaker, "echo")
        try:
            response = await client.audio.speech.create(
                model="tts-1",  # cheapest, good quality
                voice=voice,
                input=text,
                response_format="mp3",
            )
            audio_chunks.append(response.content)
        except Exception as e:
            print(f"TTS error for '{speaker}': {e}")
            continue

    # Concatenate MP3 chunks
    with open(output_path, "wb") as f:
        for chunk in audio_chunks:
            f.write(chunk)


async def synthesize_elevenlabs(lines: List[Tuple[str, str]], output_path: str):
    """Use ElevenLabs API - higher quality, higher cost."""
    import httpx

    api_key = os.environ.get("ELEVENLABS_API_KEY", "")
    if not api_key:
        raise ValueError("ELEVENLABS_API_KEY not set")

    # Default free voices
    voice_map = {
        "ANA": "EXAVITQu4vr4xnSDxMaL",       # Bella
        "CARLOS": "VR6AewLTigWG4xSOukaG",      # Arnold
    }

    audio_chunks = []
    async with httpx.AsyncClient(timeout=30) as client:
        for speaker, text in lines:
            voice_id = voice_map.get(speaker, voice_map["CARLOS"])
            r = await client.post(
                f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}",
                headers={"xi-api-key": api_key, "Content-Type": "application/json"},
                json={
                    "text": text,
                    "model_id": "eleven_multilingual_v2",
                    "voice_settings": {"stability": 0.5, "similarity_boost": 0.75},
                },
            )
            if r.status_code == 200:
                audio_chunks.append(r.content)

    with open(output_path, "wb") as f:
        for chunk in audio_chunks:
            f.write(chunk)


def split_text_to_chunks(text: str, limit: int = 4000) -> List[str]:
    """Split text into chunks under `limit` characters by sentence."""
    chunks = []
    current_chunk = ""
    for sentence in re.split(r"([.!?]+\s*)", text):
        if len(current_chunk) + len(sentence) < limit:
            current_chunk += sentence
        else:
            if current_chunk.strip():
                chunks.append(current_chunk.strip())
            current_chunk = sentence
    if current_chunk.strip():
        chunks.append(current_chunk.strip())
        
    if not chunks:
        chunks = [text]
    return chunks


async def synthesize_text(text: str, output_path: str, api_keys: dict = None, voice: str = "alloy"):
    """Lee un texto y lo guarda como MP3 con el motor de la voz (Gemini u OpenAI)."""
    if engine_for(voice) == "edge":
        return await synthesize_edge_text(text, output_path, voice)
    if engine_for(voice) == "gemini":
        return await synthesize_gemini_text(text, output_path, (api_keys or {}).get("gemini"), voice)
    openai_key = api_keys.get("openai") if api_keys else None
    if not openai_key:
        raise ValueError("Se requiere una API Key de OpenAI para generar el audio.")
    
    from openai import AsyncOpenAI
    client = AsyncOpenAI(api_key=openai_key)
    
    chunks = split_text_to_chunks(text)

    sem = asyncio.Semaphore(OPENAI_PARALELO)

    async def uno(chunk):
        async with sem:
            try:
                response = await client.audio.speech.create(model="tts-1", voice=voice, input=chunk, response_format="mp3")
                return response.content
            except Exception as e:
                print(f"TTS text chunk error: {e}")
                return None

    # Trozos en paralelo, en su orden
    audio_chunks = [a for a in await asyncio.gather(*[uno(c) for c in chunks]) if a]

    if not audio_chunks:
        raise RuntimeError("No se pudo sintetizar ningún fragmento de audio con OpenAI TTS (verifique API Key y créditos).")

    total_bytes = sum(len(c) for c in audio_chunks)
    if total_bytes < 500:
        raise RuntimeError(f"Audio generado inválido o vacío ({total_bytes} bytes).")

    with open(output_path, "wb") as f:
        for audio_chunk in audio_chunks:
            f.write(audio_chunk)


async def stream_synthesize_text(text: str, temp_path: str, final_path: str, api_keys: dict = None, voice: str = "alloy"):
    """Synthesize text using OpenAI TTS, stream MP3 chunks, and cache them locally."""
    openai_key = api_keys.get("openai") if api_keys else None
    if not openai_key:
        raise ValueError("Se requiere una API Key de OpenAI para generar el audio.")
    
    from openai import AsyncOpenAI
    client = AsyncOpenAI(api_key=openai_key)
    
    chunks = split_text_to_chunks(text)
    
    try:
        # Abrir archivo temporal para guardar la caché
        with open(temp_path, "wb") as f:
            for chunk in chunks:
                response = await client.audio.speech.create(
                    model="tts-1",
                    voice=voice,
                    input=chunk,
                    response_format="mp3",
                )
                content = response.content
                f.write(content)
                yield content
        
        # Guardar en la caché final al completar con éxito
        if os.path.exists(temp_path):
            os.makedirs(os.path.dirname(final_path), exist_ok=True)
            if os.path.exists(final_path):
                try:
                    os.remove(final_path)
                except:
                    pass
            os.rename(temp_path, final_path)
    except Exception as e:
        print(f"[TTS STREAM ERROR] {e}")
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except:
                pass
        raise



