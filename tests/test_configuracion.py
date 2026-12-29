import tempfile
import unittest
from pathlib import Path

from pimonitor.configuracion import RAIZ, ConfiguracionInvalida, cargar

VALIDA = '''
[conexion]
destino_ssh = "yo@pi"
[vigilancia]
discos = ["/", "/datos"]
servicios = ["docker"]
contenedores = ["bot"]
fallos_conocidos = ["viejo.service"]
'''


class PruebasConfiguracion(unittest.TestCase):
    def cargar(self, texto):
        with tempfile.TemporaryDirectory() as d:
            ruta = Path(d) / "configuracion.toml"
            ruta.write_text(texto, encoding="utf-8")
            return cargar(ruta)

    def test_carga_los_datos(self):
        c = self.cargar(VALIDA)
        self.assertEqual(c.destino_ssh, "yo@pi")
        self.assertEqual(c.politica.discos, ("/", "/datos"))
        self.assertEqual(c.politica.servicios, ("docker",))
        self.assertTrue(c.politica.vigila_contenedor("bot"))
        self.assertTrue(c.politica.es_fallo_conocido("viejo.service"))

    def test_el_ejemplo_es_valido(self):
        cargar(RAIZ / "configuracion.ejemplo.toml")

    def test_si_falta_el_archivo_indica_que_hacer(self):
        with self.assertRaisesRegex(ConfiguracionInvalida, "configuracion.ejemplo.toml"):
            cargar(Path("/no/existe.toml"))

    def test_sin_destino_ssh_no_hay_destino(self):
        """Sin destino, piMonitor vigila el propio equipo (modo Nativo)."""
        linea = 'destino_ssh = "yo@pi"'
        casos = {
            "sin [conexion]": VALIDA.replace("[conexion]\n" + linea, ""),
            "[conexion] vacía": VALIDA.replace(linea, ""),
            "vacío": VALIDA.replace("yo@pi", ""),
            "espacios": VALIDA.replace("yo@pi", "   "),
            "tabulador y salto": VALIDA.replace("yo@pi", r"\t\n"),
        }
        for nombre, texto in casos.items():
            with self.subTest(nombre):
                c = self.cargar(texto)
                self.assertIsNone(c.destino_ssh)
                self.assertEqual(c.politica, self.cargar(VALIDA).politica)

    def test_rechaza_datos_no_validos(self):
        casos = {
            "TOML roto": ("[conexion", "No puedo leer"),
            "sin sección": ("[conexion]\ndestino_ssh='a'", "vigilancia"),
            "falta una clave": (VALIDA.replace('servicios = ["docker"]', ""), "servicios"),
            "errata": (VALIDA + "contenedore = []", "contenedore"),
            "destino como opción de ssh": (VALIDA.replace("yo@pi", "-oProxyCommand=x"), "destino_ssh"),
            "destino que es solo un guion": (VALIDA.replace("yo@pi", "-"), "destino_ssh"),
            "destino numérico": (VALIDA.replace('"yo@pi"', "5"), "destino_ssh"),
            "destino falso": (VALIDA.replace('"yo@pi"', "false"), "destino_ssh"),
            "destino en una lista": (VALIDA.replace('"yo@pi"', "[]"), "destino_ssh"),
            "errata en [conexion]": (VALIDA.replace("destino_ssh", "destino_shh"), "destino_shh"),
            "clave de más en [conexion]": (VALIDA.replace("[vigilancia]", "puerto = 22\n[vigilancia]"), "puerto"),
            "conexion no es una sección": ("conexion = 'yo@pi'\n" + VALIDA[VALIDA.index("[vigilancia]"):],
                                           "conexion"),
            "texto en vez de lista": (VALIDA.replace('["docker"]', '"docker"'), "servicios"),
            "lista con números": (VALIDA.replace('["bot"]', "[1]"), "contenedores"),
            "sin discos": (VALIDA.replace('["/", "/datos"]', "[]"), "discos"),
        }
        for nombre, (texto, mensaje) in casos.items():
            with self.subTest(nombre), self.assertRaisesRegex(ConfiguracionInvalida, mensaje):
                self.cargar(texto)
