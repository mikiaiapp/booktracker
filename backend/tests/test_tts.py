"""Pruebas de las voces (Gemini y OpenAI) sin red: API de Gemini simulada.

    cd backend && python -m unittest tests.test_tts        (necesita httpx, lameenc, pydantic-settings)
"""
import asyncio
import base64
import json
import os
import sys
import tempfile
import unittest

os.environ.setdefault("SECRET_KEY", "test-secret-123456789012345678901234")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import httpx
from app.services import tts_service as T


def pcm_falso(segundos=1.0, rate=24000):
    return b"\x10\x20" * int(rate * segundos)


def cliente(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def ok_response(pcm, rate=24000):
    return httpx.Response(200, json={"candidates": [{"content": {"parts": [
        {"inlineData": {"mimeType": f"audio/L16;codec=pcm;rate={rate}", "data": base64.b64encode(pcm).decode()}}]}}]})


class TestVoces(unittest.TestCase):
    def test_motor_por_voz(self):
        self.assertEqual(T.engine_for("Kore"), "gemini")
        self.assertEqual(T.engine_for("nova"), "openai")

    def test_resolver_voz_segun_claves(self):
        self.assertEqual(T.resolve_voice("Kore", True, False), "Kore")
        self.assertEqual(T.resolve_voice("Kore", False, True), T.DEFAULT_OPENAI_VOICE)   # sin Gemini pero con OpenAI
        self.assertEqual(T.resolve_voice("alloy", True, False), T.DEFAULT_GEMINI_VOICE)  # sin OpenAI pero con Gemini
        self.assertEqual(T.resolve_voice("rara", True, False), T.DEFAULT_GEMINI_VOICE)   # voz desconocida
        self.assertEqual(T.resolve_voice("alloy", True, True), "alloy")

    def test_voces_del_podcast(self):
        self.assertEqual(T.podcast_voices("Zephyr"), ("Zephyr", "Puck"))
        self.assertEqual(T.podcast_voices("Charon"), ("Kore", "Charon"))
        self.assertEqual(T.podcast_voices("nova"), ("Kore", "Puck"))


class TestGemini(unittest.IsolatedAsyncioTestCase):
    def setUp(self):   # las pruebas sustituyen funciones del módulo: se restauran al acabar
        self._orig = {n: getattr(T, n) for n in ("_gemini_tts_model", "_gemini_pcm", "synthesize_gemini_text", "synthesize_podcast_gemini", "synthesize_openai")}

    def tearDown(self):
        for n, f in self._orig.items():
            setattr(T, n, f)

    async def test_respuesta_correcta(self):
        vistos = {}
        def handler(req):
            vistos["url"] = str(req.url); vistos["body"] = json.loads(req.content)
            vistos["clave"] = req.headers.get("x-goog-api-key")
            return ok_response(pcm_falso(0.5), 24000)
        async with cliente(handler) as c:
            pcm, rate = await T._gemini_pcm(c, "K", "gemini-x-tts", "Hola", {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": "Kore"}}})
        self.assertEqual(rate, 24000); self.assertGreater(len(pcm), 1000)
        self.assertIn("gemini-x-tts:generateContent", vistos["url"])
        self.assertEqual(vistos["clave"], "K")
        self.assertEqual(vistos["body"]["generationConfig"]["responseModalities"], ["AUDIO"])

    async def test_cuota_diaria_agotada(self):
        def handler(req):
            return httpx.Response(429, text='{"error":{"message":"You exceeded your current quota, per day limit"}}')
        async with cliente(handler) as c:
            with self.assertRaises(T.TTSQuotaError):
                await T._gemini_pcm(c, "K", "m", "Hola", {})

    async def test_sin_audio_en_la_respuesta(self):
        async with cliente(lambda r: httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "no"}]}}]})) as c:
            with self.assertRaises(RuntimeError):
                await T._gemini_pcm(c, "K", "m", "Hola", {})

    async def test_texto_largo_a_mp3(self):
        llamadas = []
        async def fake_model(client, key): return "m-tts"
        async def fake_pcm(client, key, model, text, speech):
            llamadas.append((text, speech)); return pcm_falso(1.0), 24000
        T._gemini_tts_model, T._gemini_pcm = fake_model, fake_pcm
        texto = ("Esta es una frase de prueba bastante larga para trocear. " * 200)
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "a.mp3")
            await T.synthesize_gemini_text(texto, out, "K", "Charon")
            data = open(out, "rb").read()
        self.assertGreater(len(llamadas), 1)                                   # se trocea
        self.assertTrue(data[:3] == b"ID3" or data[:2] == b"\xff\xfb" or data[0] == 0xFF)   # es un MP3
        self.assertEqual(llamadas[0][1]["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"], "Charon")

    async def test_podcast_dos_voces(self):
        llamadas = []
        async def fake_model(client, key): return "m-tts"
        async def fake_pcm(client, key, model, text, speech):
            llamadas.append((text, speech)); return pcm_falso(0.5), 24000
        T._gemini_tts_model, T._gemini_pcm = fake_model, fake_pcm
        lineas = [("ANA", "Hola y bienvenidos " * 40), ("CARLOS", "Gracias, Ana " * 40)] * 6
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "p.mp3")
            await T.synthesize_podcast_gemini(lineas, out, "K", "Zephyr")
            self.assertGreater(os.path.getsize(out), 500)
        self.assertGreater(len(llamadas), 1)
        cfg = llamadas[0][1]["multiSpeakerVoiceConfig"]["speakerVoiceConfigs"]
        self.assertEqual([c["speaker"] for c in cfg], ["ANA", "CARLOS"])
        self.assertEqual(cfg[0]["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"], "Zephyr")
        self.assertTrue(all(len(t) <= 3100 for t, _ in llamadas))

    async def test_podcast_elige_motor_por_voz(self):
        usado = []
        async def gem(lines, out, key, voice=None): usado.append(("gemini", voice)); open(out, "wb").write(b"x")
        async def oai(lines, out, key): usado.append(("openai", None)); open(out, "wb").write(b"x")
        T.synthesize_podcast_gemini, T.synthesize_openai = gem, oai
        guion = "ANA: Hola a todos\nCARLOS: Buenas"
        with tempfile.TemporaryDirectory() as d:
            await T.synthesize_podcast(guion, os.path.join(d, "a"), api_keys={"gemini": "G", "openai": "", "tts_voice": "alloy"})
            await T.synthesize_podcast(guion, os.path.join(d, "b"), api_keys={"gemini": "G", "openai": "O", "tts_voice": "alloy"})
            await T.synthesize_podcast(guion, os.path.join(d, "c"), api_keys={"gemini": "G", "openai": "O", "tts_voice": "Kore"})
        self.assertEqual([u[0] for u in usado], ["gemini", "openai", "gemini"])


if __name__ == "__main__":
    unittest.main()


class TestMicrosoftYCuota(unittest.TestCase):
    def test_motor_y_reserva_por_genero(self):
        self.assertEqual(T.engine_for("es-ES-ElviraNeural"), "edge")
        self.assertEqual(T.edge_fallback_voice("Kore"), "es-ES-ElviraNeural")
        self.assertEqual(T.edge_fallback_voice("Puck"), "es-ES-AlvaroNeural")
        self.assertEqual(T.edge_fallback_voice("onyx"), "es-ES-AlvaroNeural")

    def test_sin_claves_usa_microsoft(self):
        self.assertEqual(T.resolve_voice("Kore", False, False), "es-ES-ElviraNeural")
        self.assertEqual(T.resolve_voice("es-ES-AlvaroNeural", False, False), "es-ES-AlvaroNeural")

    def test_bloqueo_de_cuota(self):
        T._TTS_BLOCK.clear()
        self.assertEqual(T.tts_blocked_until("gemini"), 0.0)
        T.tts_block("gemini", 60)
        self.assertGreater(T.tts_blocked_until("gemini"), 0)
        T._TTS_BLOCK.clear()


class TestHoraLocal(unittest.TestCase):
    def test_hora_de_madrid_no_utc(self):
        from app.core.timeutil import hora_local
        import datetime
        # 2027-01-02 08:30 UTC = 09:30 en Madrid (invierno); 2027-07-02 08:30 UTC = 10:30 (verano)
        inv = datetime.datetime(2027, 1, 2, 8, 30, tzinfo=datetime.timezone.utc).timestamp()
        ver = datetime.datetime(2027, 7, 2, 8, 30, tzinfo=datetime.timezone.utc).timestamp()
        self.assertEqual(hora_local(inv), "09:30")
        self.assertEqual(hora_local(ver), "10:30")
