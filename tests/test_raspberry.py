"""Adaptadores de la Pi: detección del equipo, orden de cada modo y conversación con el guion."""
import os
import shlex
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from pimonitor.dominio.inventario import Contenedor, Servicio
from pimonitor.dominio.puertos import PiInaccesible
from pimonitor.infraestructura import raspberry
from pimonitor.infraestructura.raspberry import RaspberryNativa, RaspberryPorSSH, es_raspberry_pi

from .pi_simulada import PiSimulada, esperar, vive

DISCOS, SERVICIOS = ("/", "/mi disco"), ("docker", "a'b")


class PruebasDeteccion(unittest.TestCase):
    def test_segun_el_modelo(self):
        with tempfile.TemporaryDirectory() as d:
            modelo = Path(d) / "model"
            for contenido, esperado in [(b"Raspberry Pi 3 Model B Rev 1.2\0", True),
                                        (b"Raspberry Pi Compute Module 4 Rev 1.0\0", True),
                                        (b"Orange Pi Zero\0", False), (b"Otra Raspberry Pi", False),
                                        (b"\xff\xfe", False), (b"", False)]:
                with self.subTest(contenido):
                    modelo.write_bytes(contenido)
                    self.assertIs(es_raspberry_pi(modelo), esperado)

    def test_si_no_puede_leer_el_modelo_no_lo_es(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(es_raspberry_pi(Path(d) / "no_existe"))
            self.assertFalse(es_raspberry_pi(Path(d)))


class PruebasOrden(unittest.TestCase):
    def lanzar(self, pi):
        with patch.object(raspberry.subprocess, "Popen", side_effect=OSError("no se lanza")) as popen:
            with self.assertRaises(PiInaccesible):
                pi.leer()
        return popen.call_args

    def test_ssh_usa_la_misma_orden_de_siempre(self):
        llamada = self.lanzar(RaspberryPorSSH("yo@pi", DISCOS, SERVICIOS))
        *opciones, remoto = llamada.args[0]
        self.assertEqual(opciones, ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8",
                                    "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=3", "yo@pi"])
        self.assertEqual(shlex.split(remoto)[:3], ["exec", "sh", "-c"])
        self.assertTrue(llamada.kwargs["start_new_session"])

    def test_los_dos_modos_ejecutan_el_mismo_guion(self):
        remoto = self.lanzar(RaspberryPorSSH("yo@pi", DISCOS, SERVICIOS)).args[0][-1]
        llamada = self.lanzar(RaspberryNativa(DISCOS, SERVICIOS))
        self.assertEqual(llamada.args[0][:2], ["sh", "-c"])
        self.assertEqual(shlex.split(remoto)[1:], llamada.args[0])
        self.assertTrue(llamada.kwargs["start_new_session"])
        self.assertNotIn("@DISCOS@", llamada.args[0][2])
        self.assertNotIn("@SERVICIOS@", llamada.args[0][2])


class PruebasNativa(unittest.TestCase):
    """El adaptador conversa con un `sh` de verdad que ejecuta el guion real."""

    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.equipo = PiSimulada(carpeta.name)
        for parche in (patch.object(raspberry, "GUION", self.equipo.adaptar(raspberry.GUION)),
                       patch.dict(os.environ, PATH=self.equipo.path)):
            parche.start()
            self.addCleanup(parche.stop)
        self.pi = RaspberryNativa(DISCOS, SERVICIOS)
        self.addCleanup(self.pi.desconectar)

    def test_lee_los_datos_del_equipo(self):
        l = self.pi.leer()
        self.assertEqual((l.temperatura, l.carga, l.encendida), (61.5, (0.5, 0.4, 0.3), 1000.5))
        self.assertEqual((l.cpu_total, l.cpu_inactiva, l.cpu_espera), (531, 400, 50))
        self.assertEqual((l.ram_total, l.ram_disponible, l.swap_total, l.swap_libre), (904, 300, 903, 233))
        self.assertEqual((l.bytes_recibidos, l.bytes_enviados, l.energia), (1000, 2000, 0x50000))
        self.assertEqual((l.swap_en_ram, l.swap_en_sd), (None, None))

    def test_hace_el_inventario(self):
        i = self.pi.inventariar()
        self.assertEqual([(d.ruta, d.libre_gb, d.ocupado) for d in i.discos], [("/", 10, 67), ("/mi disco", 0.5, 50)])
        self.assertEqual(i.servicios, (Servicio("docker", "active"), Servicio("a'b", "active")))
        self.assertEqual(i.unidades_fallidas, ("viejo.service",))
        self.assertEqual(i.contenedores, (Contenedor("bot", "running", "Up 2 days"),))

    def test_mantiene_un_unico_sh_y_datos_al_dia(self):
        self.pi.leer()
        antes = self.equipo.procesos()
        self.equipo.escribir("sys/class/thermal/thermal_zone0/temp", "70000\n")
        self.assertEqual(self.pi.leer().temperatura, 70)
        self.pi.inventariar()
        self.assertEqual(len(antes), 1)
        self.assertEqual(self.equipo.procesos(), antes)

    def test_sin_un_programa_opcional_sigue_leyendo(self):
        self.equipo.programa("vcgencmd", "exit 127")
        self.equipo.programa("curl", "exit 7")
        self.assertIsNone(self.pi.leer().energia)
        self.assertIsNone(self.pi.inventariar().contenedores)

    def test_un_dato_ausente_es_pi_inaccesible(self):
        (self.equipo.carpeta / "sys/class/thermal/thermal_zone0/temp").unlink()
        with self.assertRaises(PiInaccesible):
            self.pi.leer()

    def test_si_el_sh_muere_avisa_y_se_recupera(self):
        self.pi.leer()
        os.kill(self.equipo.procesos()[0], 9)
        with self.assertRaises(PiInaccesible):
            self.pi.leer()
        self.pi.desconectar()
        self.assertEqual(self.pi.leer().temperatura, 61.5)

    def test_desconectar_termina_el_sh_y_puede_repetirse(self):
        self.pi.leer()
        self.pi.desconectar()
        self.assertEqual(self.equipo.procesos(), [])
        self.pi.desconectar()

    def test_desconectar_termina_tambien_un_programa_atascado(self):
        for programa, pedir in [("vcgencmd", self.pi.leer), ("df", self.pi.inventariar),
                                ("systemctl", self.pi.inventariar), ("curl", self.pi.inventariar)]:
            with self.subTest(programa):
                original = (self.equipo.carpeta / "bin" / programa).read_text().partition("\n")[2]
                pid = self.equipo.atascar(programa)

                def vence_la_espera(*_):
                    pid()  # no antes de que el programa esté en marcha
                    return [], [], []

                with patch.object(raspberry, "select", Mock(select=vence_la_espera)):
                    with self.assertRaisesRegex(PiInaccesible, "a tiempo"):
                        pedir()
                self.pi.desconectar()
                esperar(lambda: not vive(pid()) and not self.equipo.procesos())
                self.equipo.programa(programa, original)

    def test_un_systemctl_atascado_no_impide_el_inventario(self):
        self.equipo.atascar("systemctl")
        i = self.pi.inventariar()
        self.assertEqual([s.estado for s in i.servicios], ["desconocido", "desconocido"])
        self.assertEqual(i.unidades_fallidas, ())
        self.assertEqual(len(i.discos), 2)
        self.assertEqual(len(i.contenedores), 1)

    def test_cerrar_corta_la_peticion_en_curso_y_no_admite_mas(self):
        pid, errores = self.equipo.atascar("systemctl"), []

        def pedir():
            try:
                self.pi.inventariar()
            except BaseException as e:
                errores.append(e)

        hilo = threading.Thread(target=pedir, daemon=True)
        hilo.start()
        self.assertTrue(vive(pid()))
        self.pi.cerrar()
        hilo.join(20)  # menos que los 30 s que esperaría la petición
        self.assertFalse(hilo.is_alive())
        self.assertEqual([type(e) for e in errores], [PiInaccesible])
        esperar(lambda: not vive(pid()) and not self.equipo.procesos())
        self.comprobar_que_no_lanza_nada()
        self.pi.desconectar()
        self.comprobar_que_no_lanza_nada()

    def test_cerrar_sin_haber_conectado(self):
        self.pi.cerrar()
        self.comprobar_que_no_lanza_nada()

    def comprobar_que_no_lanza_nada(self):
        with patch.object(raspberry.subprocess, "Popen") as popen:
            for pedir in (self.pi.leer, self.pi.inventariar):
                with self.assertRaises(PiInaccesible):
                    pedir()
        popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
