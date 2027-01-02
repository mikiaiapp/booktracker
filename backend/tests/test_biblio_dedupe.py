import asyncio
import unittest

from app.services import biblio_dedupe as bd


class TituloYEdiciones(unittest.TestCase):
    def test_clave_ignora_ediciones_tildes_y_articulos(self):
        k = bd.title_key("El Médico")
        for t in ["El médico (Nueva edición)", "Medico", "El Médico - Edición ilustrada", "EL MÉDICO [Bolsillo]"]:
            self.assertEqual(bd.title_key(t), k, t)

    def test_volumenes_distintos_no_se_unen(self):
        out = bd.dedupe([{"title": "Crónicas 1"}, {"title": "Crónicas 2"}])
        self.assertEqual(len(out), 2)

    def test_dedupe_por_isbn_y_conserva_alias_e_isbns(self):
        out = bd.dedupe([
            {"title": "La sombra del viento", "isbn": "9780306406157", "year": 2001},
            {"title": "Sombra del viento, La (Edición especial)", "isbn": "0306406152", "cover_url": "c"},
            {"title": "The Shadow of the Wind", "isbn": "9780306406157", "year": 2004},
        ])
        self.assertEqual(len(out), 1)
        e = out[0]
        self.assertEqual(e["year"], 2001)
        self.assertEqual(e["cover_url"], "c")
        self.assertIn("The Shadow of the Wind", e["aliases"])
        self.assertIn("9780306406157", e["isbns"])

    def test_isbn10_e_isbn13_son_el_mismo(self):
        self.assertEqual(bd._isbn13("0306406152"), "9780306406157")


class ConIA(unittest.TestCase):
    def _run(self, entries, respuesta, falla=False):
        async def ai(system, user, max_tokens=0, api_keys=None):
            if falla:
                raise RuntimeError("cuota")
            return respuesta, "m"
        return asyncio.run(bd.cluster_with_ai(entries, "X", ai))

    def test_une_traducciones(self):
        es = [{"title": "The Shadow of the Wind"}, {"title": "La sombra del viento", "isbn": "9780306406157"}, {"title": "Otro libro"}]
        # orden interno alfabético por clave: «otro libro», «shadow of the wind», «sombra del viento»
        out = self._run(es, '{"grupos":[{"ids":[2,3],"titulo":"La sombra del viento"}]}')
        self.assertEqual(sorted(e["title"] for e in out), ["La sombra del viento", "Otro libro"])
        un = next(e for e in out if e["title"] == "La sombra del viento")
        self.assertIn("The Shadow of the Wind", un["aliases"])

    def test_no_une_volumenes_distintos(self):
        es = [{"title": "Saga 1"}, {"title": "Saga 2"}]
        out = self._run(es, '{"grupos":[{"ids":[1,2],"titulo":"Saga"}]}')
        self.assertEqual(len(out), 2)

    def test_si_la_ia_falla_se_queda_igual(self):
        es = [{"title": "A libro"}, {"title": "B libro"}]
        self.assertEqual(len(self._run(es, "", falla=True)), 2)

    def test_respuesta_basura_o_ids_invalidos(self):
        es = [{"title": "A libro"}, {"title": "B libro"}]
        self.assertEqual(len(self._run(es, "no es json")), 2)
        self.assertEqual(len(self._run(es, '{"grupos":[{"ids":[1,9],"titulo":"Z"}]}')), 2)



class ConBiblioteca(unittest.TestCase):
    def test_traducciones_cuelgan_del_libro_de_la_biblioteca(self):
        async def ai(system, user, max_tokens=0, api_keys=None):
            # «La núvia gitana» ya se une sin IA; la IA ve «fiancee gitane», «novia gitana» (biblioteca) y «veneno»
            return '{"grupos":[{"ids":[1,2],"titulo":"La novia gitana"}]}', "m"
        bib = [{"title": "La núvia gitana"}, {"title": "La fiancée gitane"}, {"title": "El veneno"}]
        out = asyncio.run(bd.reconcile(bib, ["La novia gitana"], "X", ai))
        titulos = sorted(e["title"] for e in out)
        self.assertEqual(titulos, ["El veneno", "La novia gitana"])
        nov = next(e for e in out if e["title"] == "La novia gitana")
        self.assertTrue({"La núvia gitana", "La fiancée gitane"} <= set(nov.get("aliases", [])))
        self.assertNotIn("_libonly", nov)

    def test_libro_de_la_biblioteca_sin_equivalente_no_se_anade(self):
        async def ai(*a, **k):
            return '{"grupos":[]}', "m"
        out = asyncio.run(bd.reconcile([{"title": "El veneno"}], ["Otro libro"], "X", ai))
        self.assertEqual([e["title"] for e in out], ["El veneno"])


class AnioDePublicacion(unittest.TestCase):
    def test_primera_publicacion_open_library(self):
        import httpx
        from app.services import book_identifier as bi

        class R:
            status_code = 200
            def json(self):
                return {"docs": [
                    {"title": "El infierno", "author_name": ["Carmen Mola"], "first_publish_year": 2023},
                    {"title": "Otro libro", "author_name": ["Carmen Mola"], "first_publish_year": 1999},
                    {"title": "El infierno", "author_name": ["Otra Persona"], "first_publish_year": 1950}]}

        class C:
            def __init__(self, *a, **k): pass
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return False
            async def get(self, *a, **k): return R()

        orig = httpx.AsyncClient
        httpx.AsyncClient = C
        try:
            y = asyncio.run(bi.find_publication_year("El infierno", "Carmen Mola"))
        finally:
            httpx.AsyncClient = orig
        self.assertEqual(y, 2023)


class SinIA(unittest.TestCase):
    def test_titulo_casi_identico_a_la_biblioteca_sin_ia(self):
        async def ai(*a, **k):
            raise RuntimeError("cuota")
        st = {"ok": True}
        out = asyncio.run(bd.reconcile([{"title": "La núvia gitana"}, {"title": "El veneno"}], ["La novia gitana"], "X", ai, status=st))
        nov = [e for e in out if e["title"] == "La novia gitana"]
        self.assertEqual(len(nov), 1)
        self.assertIn("La núvia gitana", nov[0]["aliases"])
        self.assertFalse(st["ok"])                       # la IA falló: se reintentará
        self.assertFalse(any(e.get("rc") for e in out))

    def test_frase_como_titulo_se_descarta(self):
        largo = "El nombre de Carmen Mola es un seudónimo de Themaldini, una productora literaria, y este libro no forma parte de su obra canónica"
        self.assertEqual(len(bd.dedupe([{"title": largo}, {"title": "El clan"}])), 1)


class TituloDeBusqueda(unittest.TestCase):
    def test_quita_punto_final_y_repeticion_bilingue(self):
        from app.services.book_identifier import search_title
        self.assertEqual(search_title("EL AÑO DEL CERDO."), "EL AÑO DEL CERDO")
        self.assertEqual(search_title("ELENA BLANCO. EL ORIGEN ELENA BLANCO. THE BEGINNING"), "ELENA BLANCO. EL ORIGEN")
        self.assertEqual(search_title("La novia gitana"), "La novia gitana")


class ArchivosConDRM(unittest.TestCase):
    def _epub(self, extra):
        import zipfile, tempfile, os
        d = tempfile.mkdtemp(); p = os.path.join(d, "t.epub")
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("mimetype", "application/epub+zip")
            for n, c in extra.items():
                z.writestr(n, c)
        return p

    def test_detecta_drm_y_no_confunde_con_fuentes(self):
        from app.services.book_parser import detect_drm
        cap = '<encryption xmlns:enc="x"><enc:EncryptedData><enc:CipherData><enc:CipherReference URI="OEBPS/ch1.xhtml"/></enc:CipherData></enc:EncryptedData></encryption>'
        fuente = '<encryption xmlns:enc="x"><enc:EncryptedData><enc:CipherData><enc:CipherReference URI="fonts/a.otf"/></enc:CipherData></enc:EncryptedData></encryption>'
        self.assertIsNotNone(detect_drm(self._epub({"META-INF/encryption.xml": cap}), "epub"))
        self.assertIsNotNone(detect_drm(self._epub({"META-INF/rights.xml": "<rights/>"}), "epub"))
        self.assertIsNone(detect_drm(self._epub({"META-INF/encryption.xml": fuente}), "epub"))
        self.assertIsNone(detect_drm(self._epub({}), "epub"))

    def test_texto_ilegible(self):
        from app.services.book_parser import texto_ilegible
        self.assertIsNotNone(texto_ilegible([{"text": "«¬∑Ø" * 400}]))
        self.assertIsNone(texto_ilegible([{"text": "Había una vez un libro muy bonito que se leía sin problemas. " * 30}]))


class NoSonObras(unittest.TestCase):
    def test_antologias_adaptaciones_y_homenajes(self):
        for t in ["Maestros de la Prosa - Bram Stoker", "Los mejores cuentos de Bram Stoker", "Drácula (traducido y adaptado)",
                  "Novelistas Imprescindibles - Bram Stoker", "Study guide: Dracula"]:
            self.assertTrue(bd.no_es_obra(t, "Bram Stoker"), t)
        for t in ["El invitado de Drácula", "La joya de las siete estrellas", "Eat That Frog"]:
            self.assertFalse(bd.no_es_obra(t, "Bram Stoker"), t)
        self.assertEqual(len(bd.dedupe([{"title": "Los mejores cuentos de Bram Stoker"}, {"title": "El entierro de las ratas"}], "Bram Stoker")), 1)

    def test_packs_de_libros(self):
        for t in ["Cemetery of Forgotten Series 4 Books Collection Set by Carlos Ruiz Zafon",
                  "Cemetery of Forgotten Series 3 Books Collection Set by Carlos Ruiz Zafon"]:
            self.assertTrue(bd.no_es_obra(t, "Carlos Ruiz Zafón"), t)


class TituloConArticuloAlFinal(unittest.TestCase):
    def test_articulo_invertido_y_tapa_dura(self):
        self.assertEqual(bd.title_key("LABERINTO DE LOS ESPIRITUS, EL"), bd.title_key("El Laberinto de los Espíritus"))
        self.assertEqual(bd.title_key("El prisionero del cielo T/D"), bd.title_key("El Prisionero del cielo"))


class Descartes(unittest.TestCase):
    def _run(self, respuesta, st):
        async def ai(*a, **k):
            return respuesta, "m"
        return asyncio.run(bd.reconcile([{"title": "Antes del alba"}, {"title": "Cuentos de otros"}], [], "X", ai, status=st))

    def test_marca_lo_que_no_es_obra_sin_borrarlo(self):
        out = self._run('{"grupos":[],"descartar":[2]}', {"ok": True})
        self.assertEqual([bool(e.get("descartada")) for e in out], [False, True])

    def test_respuesta_cortada_no_marca_como_limpio(self):
        st = {"ok": True}
        out = self._run('{"grupos":[{"ids":[1,', st)
        self.assertFalse(st["ok"])
        self.assertFalse(any(e.get("rc") for e in out))

    def test_frases_de_la_ia_no_son_titulos(self):
        for t in ["No tiene traducción.", "El título es \"¡Tráguese ese sapo!", "Sin traducir.", "Smith 3-Book Collection"]:
            self.assertTrue(bd.no_es_obra(t), t)


if __name__ == "__main__":
    unittest.main()


class FormatoDelResumen(unittest.TestCase):
    def test_necesita_estilo(self):
        from types import SimpleNamespace as N
        from app.workers.tasks import _necesita_estilo
        base = dict(raw_text="x" * 500, summary_status="done")
        largo = "Elena entra en el piso y encuentra la nota. " * 3
        self.assertTrue(_necesita_estilo(N(summary=largo, **base)))                                  # sin Apunte
        self.assertFalse(_necesita_estilo(N(summary="En este capítulo Elena entra. Apunte: algo. " + largo, **base)))   # empezar así ya no se rehace
        self.assertFalse(_necesita_estilo(N(summary=largo + "\n\nApunte: pista importante.", **base)))
        self.assertFalse(_necesita_estilo(N(summary=largo, raw_text="corto", summary_status="done")))   # sin texto
        self.assertFalse(_necesita_estilo(N(summary=largo, raw_text="x" * 500, summary_status="skipped")))


class EsperaPorCuota(unittest.TestCase):
    def test_segundos_hasta_cuota(self):
        import time
        from app.services import ai_analyzer as A
        A._BLACKLIST.clear()
        self.assertEqual(A.segundos_hasta_cuota(), 0)
        A._BLACKLIST["k1"] = (time.time() + 600, "cuota", "quota")
        A._BLACKLIST["k2"] = (time.time() + 90, "cuota", "quota")
        A._BLACKLIST["k3"] = (time.time() + 30, "no disponible", "dead")     # no cuenta: no es de cuota
        self.assertTrue(90 <= A.segundos_hasta_cuota() <= 100)
        A._BLACKLIST.clear()


class ApuntesPorLotes(unittest.TestCase):
    def test_generar_apuntes_lee_el_array_y_quita_el_prefijo(self):
        from app.services import ai_analyzer as A
        orig = A._call_ai_with_retry
        async def falso(system, user, max_tokens, **k):
            return '[{"n":1,"apunte":"Apunte: Elena empieza a dudar de Buendía y la pista del reloj pasa a ser clave."},{"n":2,"apunte":"corto"},{"n":3,"apunte":"El clan gana peso como amenaza central de la trama."}]', "m"
        A._call_ai_with_retry = falso
        try:
            out, m = asyncio.run(A.generar_apuntes([("a", "x" * 50, []), ("b", "y" * 50, ["h"]), ("c", "z" * 50, None)], "L", "A"))
        finally:
            A._call_ai_with_retry = orig
        self.assertEqual(sorted(out), [1, 3])                          # el 2 es demasiado corto
        self.assertTrue(out[1].startswith("Elena empieza"))            # sin «Apunte:» duplicado
