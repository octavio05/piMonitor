"""Leyenda de temperatura: estados de energía, su aviso y lo que recibe el panel."""
import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock

from pimonitor.aplicacion.consultas import ConsultarEstado, ConsultarHistorico
from pimonitor.aplicacion.vigilar import Situacion, VigilarPi
from pimonitor.dominio.energia import EstadoEnergia
from pimonitor.dominio.politica import Nivel, Politica
from pimonitor.dominio.puertos import PiInaccesible
from pimonitor.dominio.vigilancia import Vigilancia
from pimonitor.infraestructura.raspberry_ssh import interpretar_lectura
from pimonitor.infraestructura.sqlite import BaseSQLite, MedicionesSQLite, SucesosSQLite
from pimonitor.interfaz.web import PANEL, crear_servidor

from .test_dominio import POLITICA, SANO, medir

TENSION, FRENADA = "▲ Tensión baja ahora", "▲ CPU frenada ahora"
HUBO_TENSION, HUBO_FRENADA = "Hubo tensión baja desde el arranque", "La CPU se frenó desde el arranque"
NORMAL, DESCONOCIDO = "Sin frenos ni tensión baja", "Estado de alimentación desconocido"
EN_ORDEN = [TENSION, FRENADA, HUBO_TENSION, HUBO_FRENADA, NORMAL, DESCONOCIDO]
# Límites distintos de los predeterminados: delatan un valor escrito a mano.
OTROS_LIMITES = Politica(discos=("/", "/usb"), servicios=("plex",), contenedores=("bot",),
                         temperatura_aviso=61.5, temperatura_critica=68, disco_aviso=55)


class PruebasEstadoEnergia(unittest.TestCase):
    def comprobar(self, casos):
        for bits, texto in casos:
            with self.subTest(bits=bits if bits is None else hex(bits)):
                self.assertEqual(EstadoEnergia.desde(bits).texto, texto)

    def test_cada_bit_por_separado(self):
        self.comprobar([(0x1, TENSION), (0x2, FRENADA), (0x4, FRENADA), (0x8, FRENADA),
                        (0x10000, HUBO_TENSION), (0x20000, HUBO_FRENADA),
                        (0x40000, HUBO_FRENADA), (0x80000, HUBO_FRENADA)])

    def test_sin_bits_y_sin_dato_no_son_lo_mismo(self):
        self.comprobar([(0, NORMAL), (None, DESCONOCIDO)])

    def test_con_varios_bits_gana_el_primero_de_la_lista(self):
        self.comprobar([(0xF000F, TENSION), (0xF0001, TENSION), (0x3, TENSION),
                        (0xF000E, FRENADA), (0x10002, FRENADA), (0x50004, FRENADA),
                        (0xF0000, HUBO_TENSION), (0x50000, HUBO_TENSION),
                        (0xE0000, HUBO_FRENADA)])

    def test_ignora_los_bits_sin_significado(self):
        self.comprobar([(0x10, NORMAL), (0x8000, NORMAL), (0x100000, NORMAL), (0x100011, TENSION)])


class PruebasAvisoAlimentacion(unittest.TestCase):
    def test_solo_depende_del_bit_de_tension_actual(self):
        for bits, avisa in [(0x1, True), (0x3, True), (0xF, True), (0x50005, True), (0xF000F, True),
                            (None, False), (0, False), (0x2, False), (0x4, False), (0x8, False),
                            (0x10000, False), (0xF000E, False)]:
            with self.subTest(bits=bits if bits is None else hex(bits)):
                textos = [p.texto for p in POLITICA.revisar_medicion(medir(energia=bits))]
                self.assertEqual(textos, ["Alimentación insuficiente"] if avisa else [])

    def test_se_abre_y_se_resuelve_aunque_quede_el_historico(self):
        v = Vigilancia(POLITICA)
        def repetir(bits):
            return [s for _ in range(3) for s in v.anotar_medicion(medir(energia=bits))]
        self.assertEqual([(s.nivel, s.texto) for s in repetir(0x50005)],
                         [(Nivel.CRITICO, "Alimentación insuficiente")])
        self.assertEqual([(s.nivel, s.texto) for s in repetir(0x50000)],
                         [(Nivel.OK, "Resuelto: Alimentación insuficiente")])


class PruebasConsultarEstado(unittest.TestCase):
    def consultar(self, politica=POLITICA, **situacion):
        consulta = ConsultarEstado(Mock(situacion=Situacion(**situacion)),
                                   Mock(**{"ultimos.return_value": []}), politica, 5)
        return json.loads(json.dumps(consulta.ejecutar()))

    def test_texto_actual_en_cada_estado(self):
        for bits, texto in [(0x1, TENSION), (0x4, FRENADA), (0x10000, HUBO_TENSION),
                            (0x20000, HUBO_FRENADA), (0, NORMAL), (None, DESCONOCIDO)]:
            with self.subTest(texto):
                e = self.consultar(medicion=medir(energia=bits))
                self.assertEqual(e["medicion"]["energia"], texto)
                self.assertIn(texto, [x["texto"] for x in e["leyenda_energia"]])

    def test_leyenda_completa_ordenada_y_con_condiciones(self):
        leyenda = self.consultar(medicion=medir())["leyenda_energia"]
        self.assertEqual([x["texto"] for x in leyenda], EN_ORDEN)
        for x in leyenda:
            self.assertEqual(set(x), {"texto", "cuando"})
            self.assertTrue(x["cuando"].strip())
        self.assertEqual(len({x["cuando"] for x in leyenda}), 6)

    def test_limites_de_la_politica(self):
        self.assertEqual(self.consultar(OTROS_LIMITES)["limites"], {"temp": 61.5, "critica": 68, "disco": 55})

    def test_sin_medicion_todavia_hay_leyenda(self):
        e = self.consultar()
        self.assertIsNone(e["medicion"])
        self.assertFalse(e["conectado"])
        self.assertEqual([x["texto"] for x in e["leyenda_energia"]], EN_ORDEN)


class PruebasRespuestaDeLaPi(unittest.TestCase):
    def test_interpreta_vcgencmd(self):
        lineas = ["temp 61000", "carga 1 1 1 1/1 1", "uptime 1000 1", "stat cpu 1 1 1 1 1 1 1 1",
                  "MemTotal: 900", "MemAvailable: 300", "SwapTotal: 900", "SwapFree: 400"]
        for respuesta, texto in [("energia throttled=0x0", NORMAL), ("energia throttled=0x50005", TENSION),
                                 ("energia throttled=0xE0008", FRENADA), ("energia ", DESCONOCIDO),
                                 ("energia error=1", DESCONOCIDO)]:
            with self.subTest(respuesta):
                lectura = interpretar_lectura(lineas + [respuesta])
                self.assertEqual(EstadoEnergia.desde(lectura.energia).texto, texto)


class PruebasAceptacion(unittest.TestCase):
    """De la lectura de la Pi (doble) a la respuesta web, con SQLite y servidor reales."""

    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        base = BaseSQLite(Path(carpeta.name) / "prueba.db")
        mediciones, sucesos = MedicionesSQLite(base), SucesosSQLite(base)
        self.pi = Mock(**{"inventariar.return_value": SANO})
        self.vigilar = VigilarPi(self.pi, Vigilancia(OTROS_LIMITES), mediciones, sucesos, Mock(), 5, 30, 30)
        # Puerto 0: el sistema elige uno libre.
        servidor = crear_servidor(0, ConsultarEstado(self.vigilar, sucesos, OTROS_LIMITES, 5),
                                  ConsultarHistorico(mediciones))
        self.puerto = servidor.server_address[1]
        hilo = threading.Thread(target=servidor.serve_forever, args=(0.05,))
        hilo.start()
        self.addCleanup(hilo.join)
        self.addCleanup(servidor.server_close)
        self.addCleanup(servidor.shutdown)

    def pedir(self, ruta):
        c = http.client.HTTPConnection("127.0.0.1", self.puerto, timeout=5)
        self.addCleanup(c.close)
        c.request("GET", ruta, headers={"Host": "127.0.0.1:0"})
        r = c.getresponse()
        self.assertEqual(r.status, 200)
        return r.read().decode()

    def test_tarjeta_y_leyenda_reciben_los_mismos_textos(self):
        for bits, texto in [(0xF000F, TENSION), (0xF000E, FRENADA), (0xF0000, HUBO_TENSION),
                            (0xE0000, HUBO_FRENADA), (0, NORMAL), (None, DESCONOCIDO)]:
            with self.subTest(texto):
                self.pi.leer.return_value = medir(energia=bits).lectura
                self.assertTrue(self.vigilar.paso())
                e = json.loads(self.pedir("/api/estado"))
                self.assertEqual(e["medicion"]["energia"], texto)
                self.assertEqual([x["texto"] for x in e["leyenda_energia"]], EN_ORDEN)
                self.assertEqual((e["limites"]["temp"], e["limites"]["critica"]), (61.5, 68))

    def test_la_leyenda_sigue_sin_conexion(self):
        self.pi.leer.side_effect = PiInaccesible("sin red")
        self.assertFalse(self.vigilar.paso())
        e = json.loads(self.pedir("/api/estado"))
        self.assertEqual(e["error"], "sin red")
        self.assertEqual([x["texto"] for x in e["leyenda_energia"]], EN_ORDEN)

    def test_el_panel_no_repite_los_textos_del_dominio(self):
        panel = self.pedir("/")
        self.assertEqual(panel, PANEL.read_text(encoding="utf-8"))
        self.assertIn("Leyenda de temperatura", panel)
        for estado in EstadoEnergia:
            with self.subTest(estado.name):
                self.assertNotIn(estado.texto.removeprefix("▲ "), panel)
                self.assertNotIn(estado.cuando, panel)


if __name__ == "__main__":
    unittest.main()
