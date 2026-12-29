"""Swap en uso: tamaño real y lo que ocupa comprimida (RAM + tarjeta SD)."""
import http.client
import json
import sqlite3
import subprocess
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

from pimonitor.aplicacion.consultas import ConsultarEstado, ConsultarHistorico
from pimonitor.aplicacion.vigilar import Situacion, VigilarPi
from pimonitor.dominio.puertos import PiInaccesible
from pimonitor.dominio.vigilancia import Vigilancia
from pimonitor.infraestructura.raspberry_ssh import GUION, RaspberryPorSSH, interpretar_lectura
from pimonitor.infraestructura.sqlite import BaseSQLite, MedicionesSQLite, SucesosSQLite
from pimonitor.interfaz.web import crear_servidor

from .test_dominio import POLITICA, SANO, medir

COMUNES = ["temp 61000", "carga 1 1 1 1/1 1", "uptime 1000 1", "stat cpu 1 1 1 1 1 1 1 1",
           "MemTotal: 925696", "MemAvailable: 307200", "SwapTotal: 924672", "SwapFree: 238592",
           "energia throttled=0x0"]
# Salida real de la Pi.
MM_STAT = "614465536 124270677 128512000        0 216580096      228   747289     3029   186126"
BD_STAT = "43948     2194    46066"
ZRAM_RAM, ZRAM_SD = "zram_ram " + MM_STAT, "zram_sd " + BD_STAT
EN_RAM, EN_SD = 122.55859375, 171.671875
CLAVES_ANTERIORES = {"temp", "carga", "encendida", "energia", "cpu", "espera", "bajada", "subida",
                     "ram", "ram_total", "ram_disponible", "swap", "swap_total"}
CLAVES_NUEVAS = {"swap_ocupada", "swap_en_ram", "swap_en_sd"}


class PruebasSwapOcupada(unittest.TestCase):
    def test_suma_ram_y_sd(self):
        self.assertEqual(medir(swap_en_ram=EN_RAM, swap_en_sd=EN_SD).swap_ocupada, 294.23046875)

    def test_cero_es_un_dato(self):
        for ram, sd, suma in [(0.0, 0.0, 0), (0.0, 5.0, 5), (5.0, 0.0, 5)]:
            with self.subTest(ram=ram, sd=sd):
                self.assertEqual(medir(swap_en_ram=ram, swap_en_sd=sd).swap_ocupada, suma)

    def test_si_falta_algo_no_hay_dato(self):
        for ram, sd in [(None, None), (5.0, None), (None, 5.0)]:
            with self.subTest(ram=ram, sd=sd):
                self.assertIsNone(medir(swap_en_ram=ram, swap_en_sd=sd).swap_ocupada)

    def test_no_influye_en_los_avisos(self):
        self.assertEqual(POLITICA.revisar_medicion(medir(swap_en_ram=9e9, swap_en_sd=9e9)),
                         POLITICA.revisar_medicion(medir()))


class PruebasInterpretarSwap(unittest.TestCase):
    def comprobar(self, extra, ram, sd):
        l = interpretar_lectura(COMUNES + extra)
        self.assertEqual((l.swap_en_ram, l.swap_en_sd), (ram, sd))
        self.assertEqual((l.swap_total, l.swap_libre, l.energia), (903, 233, 0))

    def test_datos_reales(self):
        self.comprobar([ZRAM_RAM, ZRAM_SD], EN_RAM, EN_SD)

    def test_sin_bd_stat_la_sd_es_cero(self):
        self.comprobar([ZRAM_RAM], EN_RAM, 0)

    def test_sin_mm_stat_no_hay_datos(self):
        self.comprobar([ZRAM_SD], None, None)

    def test_sin_ninguno_no_hay_datos(self):
        self.comprobar([], None, None)

    def test_zram_vacia(self):
        self.comprobar(["zram_ram 0 0 0 0 0 0 0 0 0", "zram_sd 0 0 0"], 0, 0)

    def test_linea_cortada_es_una_respuesta_incompleta(self):
        pi = RaspberryPorSSH("prueba", (), ())
        with patch.object(pi, "_intercambiar", return_value=COMUNES + ["zram_ram 614465536"]):
            with self.assertRaises(PiInaccesible):
                pi.leer()


class PruebasGuion(unittest.TestCase):
    """Ejecuta el guion con el `sh` de este PC y una carpeta que imita a zram0."""

    def leer(self, **archivos):
        with tempfile.TemporaryDirectory() as carpeta:
            for nombre, texto in archivos.items():
                (Path(carpeta) / nombre).write_text(texto + "\n")
            guion = GUION.replace("/sys/block/zram0", carpeta)
            r = subprocess.run(["sh", "-c", guion], input="F\n", capture_output=True, text=True, timeout=20)
        lineas = r.stdout.splitlines()
        self.assertEqual(lineas[-1], "FIN")
        self.assertTrue(lineas[-2].startswith("energia"))
        return [l for l in lineas if l.startswith("zram")]

    def test_emite_solo_lo_que_existe(self):
        for archivos, esperado in [({"mm_stat": MM_STAT, "bd_stat": BD_STAT}, [ZRAM_RAM, ZRAM_SD]),
                                   ({"mm_stat": MM_STAT}, [ZRAM_RAM]),
                                   ({"bd_stat": BD_STAT}, [ZRAM_SD]), ({}, [])]:
            with self.subTest(sorted(archivos)):
                self.assertEqual(self.leer(**archivos), esperado)

    def test_admite_espacios_al_principio(self):
        self.assertEqual(self.leer(mm_stat="   " + MM_STAT), [ZRAM_RAM])


class PruebasConsultarEstado(unittest.TestCase):
    def consultar(self, **cambios):
        consulta = ConsultarEstado(Mock(situacion=Situacion(medicion=medir(**cambios))),
                                   Mock(**{"ultimos.return_value": []}), POLITICA, 5)
        return json.loads(json.dumps(consulta.ejecutar()))["medicion"]

    def test_con_datos(self):
        m = self.consultar(swap_en_ram=EN_RAM, swap_en_sd=EN_SD)
        self.assertEqual((m["swap_ocupada"], m["swap_en_ram"], m["swap_en_sd"]), (EN_RAM + EN_SD, EN_RAM, EN_SD))

    def test_sin_datos_son_nulos(self):
        m = self.consultar()
        self.assertEqual([m[c] for c in sorted(CLAVES_NUEVAS)], [None] * 3)

    def test_conserva_las_claves_y_valores_anteriores(self):
        con, sin = self.consultar(swap_en_ram=EN_RAM, swap_en_sd=EN_SD), self.consultar()
        self.assertEqual(set(con), CLAVES_ANTERIORES | CLAVES_NUEVAS)
        self.assertEqual({c: con[c] for c in CLAVES_ANTERIORES}, {c: sin[c] for c in CLAVES_ANTERIORES})
        self.assertEqual((con["swap"], con["swap_total"]), (500, 900))


class PruebasAceptacion(unittest.TestCase):
    """De la respuesta en texto de la Pi a la web, con SQLite y servidor reales."""

    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.ruta = Path(carpeta.name) / "prueba.db"
        base = BaseSQLite(self.ruta)
        self.mediciones, sucesos = MedicionesSQLite(base), SucesosSQLite(base)
        pi = RaspberryPorSSH("prueba", (), ())
        self.respuesta = []
        for nombre, doble in [("_intercambiar", lambda *_: self.respuesta), ("inventariar", lambda: SANO)]:
            parche = patch.object(pi, nombre, side_effect=doble)
            parche.start()
            self.addCleanup(parche.stop)
        self.notificador = Mock()
        self.vigilar = VigilarPi(pi, Vigilancia(POLITICA), self.mediciones, sucesos, self.notificador, 5, 30, 30)
        servidor = crear_servidor(0, ConsultarEstado(self.vigilar, sucesos, POLITICA, 5),
                                  ConsultarHistorico(self.mediciones))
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
        return json.loads(r.read())

    def ronda(self, *extra):
        self.respuesta = COMUNES + list(extra)
        self.assertTrue(self.vigilar.paso())
        return self.pedir("/api/estado")["medicion"]

    def test_cada_ronda_actualiza_el_desglose(self):
        for extra, esperado in [((ZRAM_RAM, ZRAM_SD), (EN_RAM + EN_SD, EN_RAM, EN_SD)),
                                ((ZRAM_RAM,), (EN_RAM, EN_RAM, 0)), ((), (None, None, None))]:
            with self.subTest(extra=len(extra)):
                m = self.ronda(*extra)
                self.assertEqual((m["swap_ocupada"], m["swap_en_ram"], m["swap_en_sd"]), esperado)
                self.assertEqual((m["swap"], m["swap_total"]), (670, 903))
        self.notificador.avisar.assert_not_called()

    def test_el_historico_guarda_lo_mismo_que_antes(self):
        self.ronda(ZRAM_RAM, ZRAM_SD)
        with closing(sqlite3.connect(self.ruta)) as b:
            columnas = [c[1] for c in b.execute("PRAGMA table_info(muestras)")]
            filas = b.execute("SELECT uptime, temp, ram, swap FROM muestras").fetchall()
        self.assertEqual(columnas, ["t", "uptime", "temp", "carga", "cpu", "espera", "ram", "swap", "baja", "sube"])
        self.assertEqual(filas, [(1000, 61, 604, 670)])
        h = self.pedir("/api/historico?rango=15m")
        self.assertEqual(h["columnas"], ["t", *columnas[2:]])
        self.assertEqual(h["filas"][0][h["columnas"].index("swap")], 670)


if __name__ == "__main__":
    unittest.main()
