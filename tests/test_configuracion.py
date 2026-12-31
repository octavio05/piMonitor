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
        c = cargar(RAIZ / "configuracion.ejemplo.toml")
        self.assertIs(c.red_abierta, False)

    def test_el_ejemplo_explica_bien_como_abrir_la_red(self):
        """Basta con quitar la almohadilla de las dos líneas."""
        texto = (RAIZ / "configuracion.ejemplo.toml").read_text(encoding="utf-8")
        for linea in ("[red]", "abierta = true"):
            self.assertEqual(texto.count("\n# " + linea), 1)
            texto = texto.replace("\n# " + linea, "\n" + linea)
        c = self.cargar(texto)
        self.assertIs(c.red_abierta, True)
        self.assertEqual(c.politica, cargar(RAIZ / "configuracion.ejemplo.toml").politica)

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

    def test_red_abierta_o_cerrada(self):
        for nombre, red, abierta in [("sin [red]", "", False), ("false", "[red]\nabierta = false", False),
                                     ("true", "[red]\nabierta = true", True)]:
            with self.subTest(nombre):
                c = self.cargar(VALIDA + red)
                self.assertIs(c.red_abierta, abierta)
                self.assertEqual((c.destino_ssh, c.politica), ("yo@pi", self.cargar(VALIDA).politica))

    def test_rechaza_una_red_no_valida(self):
        casos = {
            "vacía": ("[red]", r"Falta en \[red\]: abierta"),
            "clave antigua": ('[red]\ndirecciones = ["192.168.1.10"]', r"Falta en \[red\]: abierta"),
            "clave antigua además de la nueva": ('[red]\nabierta = true\ndirecciones = ["192.168.1.10"]',
                                                 r"No reconozco en \[red\]: direcciones"),
            "clave desconocida": ("[red]\nabierta = true\npuerto = 80", r"No reconozco en \[red\]: puerto"),
            "errata en la sección": ("[redes]\nabierta = true", "No reconozco en el archivo: redes"),
            "varias secciones": ("[[red]]\nabierta = true", r"\[red\] debe ser una sección"),
        }
        for valor in ("1", "0", "1.0", '"true"', '"false"', '""', "[]", "[true]", "{}"):
            casos[f"abierta = {valor}"] = (f"[red]\nabierta = {valor}", "«abierta» debe ser true o false")
        for nombre, (texto, mensaje) in casos.items():
            with self.subTest(nombre), self.assertRaisesRegex(ConfiguracionInvalida, mensaje):
                self.cargar(VALIDA + texto)

    def test_rechaza_una_red_que_no_es_seccion(self):
        for valor in ("true", "false", '"abierta"', "[]"):
            with self.subTest(valor), self.assertRaisesRegex(ConfiguracionInvalida, r"\[red\] debe ser una sección"):
                self.cargar(f"red = {valor}\n" + VALIDA)
