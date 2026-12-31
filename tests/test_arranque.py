"""El programa completo: elección de modo, arranque y cierre.

Ejecuta una copia temporal del paquete, con otro puerto y una Pi simulada, porque
`pimonitor.__main__` arranca al importarse y usa la configuración y el histórico reales.
"""
import http.client
import json
import os
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from pimonitor.configuracion import RAIZ

from .pi_simulada import PiSimulada, esperar, vive

VIGILANCIA = '''
[vigilancia]
discos = ["/"]
servicios = ["docker"]
contenedores = ["bot"]
fallos_conocidos = ["viejo.service"]
'''
CON_DESTINO = '[conexion]\ndestino_ssh = "yo@pi"\n' + VIGILANCIA
# Ctrl+C debe funcionar aunque las pruebas se lancen en segundo plano, donde se ignora SIGINT.
LANZADOR = ("import runpy, signal; signal.signal(signal.SIGINT, signal.default_int_handler); "
            "runpy.run_module('pimonitor', run_name='__main__')")


class PruebasArranque(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.carpeta = Path(carpeta.name)
        self.equipo = PiSimulada(self.carpeta)
        # Anota cómo lo llaman y ejecuta la orden remota en este equipo.
        self.equipo.programa("ssh", f'printf "%s\\n" "$@" >"{self.carpeta}/ssh.log"\n'
                                    'for orden; do :; done\nexec sh -c "$orden"')
        self.base = self.carpeta / "datos" / "historico.db"
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.puerto = s.getsockname()[1]
        shutil.copytree(RAIZ / "pimonitor", self.carpeta / "pimonitor", ignore=shutil.ignore_patterns("__pycache__"))
        self.cambiar("configuracion.py", "PUERTO = 8765", f"PUERTO = {self.puerto}")
        self.cambiar("configuracion.py", "CADA = 5 ", "CADA = 0.5 ")
        raspberry = self.carpeta / "pimonitor/infraestructura/raspberry.py"
        raspberry.write_text(self.equipo.adaptar(raspberry.read_text(encoding="utf-8")), encoding="utf-8")

    def cambiar(self, archivo, antes, despues):
        ruta = self.carpeta / "pimonitor" / archivo
        texto = ruta.read_text(encoding="utf-8")
        self.assertEqual(texto.count(antes), 1, f"{antes!r} en {archivo}")
        ruta.write_text(texto.replace(antes, despues), encoding="utf-8")

    def lanzar(self, configuracion):
        (self.carpeta / "configuracion.toml").write_text(configuracion, encoding="utf-8")
        with open(self.carpeta / "errores.log", "wb") as errores:
            p = subprocess.Popen([sys.executable, "-c", LANZADOR], cwd=self.carpeta, stdout=subprocess.PIPE,
                                 stderr=errores, text=True, encoding="utf-8",
                                 env={**os.environ, "PATH": self.equipo.path, "PYTHONPATH": str(self.carpeta),
                                      "PYTHONIOENCODING": "utf-8"})
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        return p

    def errores(self):
        return (self.carpeta / "errores.log").read_text(encoding="utf-8")

    def arrancar(self, configuracion):
        p = self.lanzar(configuracion)
        linea = p.stdout.readline()
        self.assertIn(f"http://127.0.0.1:{self.puerto}", linea, self.errores())
        return p, linea

    def pedir(self, ruta):
        with closing(http.client.HTTPConnection("127.0.0.1", self.puerto, timeout=20)) as c:
            c.request("GET", ruta)
            r = c.getresponse()
            self.assertEqual(r.status, 200)
            return json.loads(r.read())

    def muestra_posterior(self, a=0):
        """Espera a una muestra de un segundo posterior y devuelve el suyo, que es su clave."""
        def ultima():
            t = int(self.pedir("/api/estado")["t"] or 0)
            return t if t > a else None
        return esperar(ultima)

    def en_disco(self):
        with closing(sqlite3.connect(self.base)) as b:
            return [t for t, in b.execute("SELECT t FROM muestras ORDER BY t")]

    def muestra_pendiente(self):
        """La primera ronda hace limpieza y escribe; la siguiente ya queda pendiente."""
        t = self.muestra_posterior(self.muestra_posterior())
        self.assertNotIn(t, self.en_disco())
        return t

    def comprobar_cierre(self, p):
        self.assertEqual(p.wait(30), 0, self.errores())
        self.assertEqual(self.equipo.procesos(), [])

    def test_nativo_de_principio_a_fin(self):
        p, linea = self.arrancar(VIGILANCIA)
        self.assertIn("modo Nativo", linea)
        t = self.muestra_pendiente()
        estado = self.pedir("/api/estado")
        self.assertTrue(estado["conectado"])
        self.assertEqual(estado["medicion"]["temp"], 61.5)
        self.assertEqual(estado["inventario"]["contenedores"][0]["nombre"], "bot")
        self.assertGreaterEqual(self.pedir("/api/historico?rango=15m")["filas"][-1][0] + 4, t)
        self.assertIn(t, self.en_disco())  # la consulta ha escrito lo pendiente
        t = self.muestra_posterior(self.en_disco()[-1])
        self.assertNotIn(t, self.en_disco())
        esperar(lambda: len(self.equipo.procesos()) == 1)
        p.send_signal(signal.SIGTERM)
        self.comprobar_cierre(p)
        self.assertIn(t, self.en_disco())
        self.assertFalse((self.carpeta / "ssh.log").exists())

    def test_nativo_guarda_lo_pendiente_con_ctrl_c(self):
        p, _ = self.arrancar('[conexion]\ndestino_ssh = "  "\n' + VIGILANCIA)
        t = self.muestra_pendiente()
        p.send_signal(signal.SIGINT)
        self.comprobar_cierre(p)
        self.assertIn(t, self.en_disco())
        self.assertFalse((self.carpeta / "ssh.log").exists())

    def test_nativo_guarda_lo_pendiente_si_falla_la_vigilancia(self):
        p, _ = self.arrancar(VIGILANCIA)
        t = self.muestra_pendiente()
        with closing(sqlite3.connect(self.base)) as b:
            b.execute("DROP TABLE eventos")
        self.equipo.escribir("sys/class/thermal/thermal_zone0/temp", "99000\n")  # el aviso no podrá guardarse
        p.wait(30)
        self.assertIn("no such table: eventos", self.errores())
        self.assertIn(t, self.en_disco())
        self.assertEqual(self.equipo.procesos(), [])

    def test_ssh_escribe_cada_muestra_al_momento(self):
        (self.carpeta / "proc/device-tree/model").unlink()  # el PC no tiene por qué ser una Pi
        p, linea = self.arrancar(CON_DESTINO)
        self.assertIn("modo SSH", linea)
        t = self.muestra_posterior(self.muestra_posterior())
        self.assertIn(t, self.en_disco())
        argumentos = (self.carpeta / "ssh.log").read_text(encoding="utf-8").splitlines()
        self.assertEqual(argumentos[:10], ["-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-o",
                                           "ServerAliveInterval=5", "-o", "ServerAliveCountMax=3", "yo@pi"])
        self.assertTrue(argumentos[10].startswith("exec sh -c "))
        p.send_signal(signal.SIGTERM)
        self.comprobar_cierre(p)

    def codigo_desde_la_red(self, host):
        # 127.0.0.2 solo contesta si escucha en todas las direcciones, no solo en 127.0.0.1.
        with closing(http.client.HTTPConnection("127.0.0.2", self.puerto, timeout=20)) as c:
            c.request("GET", "/api/estado", headers={"Host": f"{host}:{self.puerto}"})
            return c.getresponse().status

    def test_con_la_red_abierta_lo_indica(self):
        p, _ = self.arrancar(VIGILANCIA + "[red]\nabierta = true\n")
        self.muestra_posterior()  # sigue contestando en 127.0.0.1
        for host, codigo in [("192.168.1.10", 200), ("web-mala.com", 403)]:
            with self.subTest(host):
                self.assertEqual(self.codigo_desde_la_red(host), codigo)
        p.send_signal(signal.SIGTERM)
        self.comprobar_cierre(p)
        lineas = p.stdout.read().splitlines()
        self.assertEqual(len(lineas), 1, lineas)
        self.assertRegex(lineas[0], f"^Desde la red local: http://.+:{self.puerto}$")

    def test_con_la_red_cerrada_no_la_menciona(self):
        for nombre, red in [("sin [red]", ""), ("abierta = false", "[red]\nabierta = false\n")]:
            with self.subTest(nombre):
                p, _ = self.arrancar(VIGILANCIA + red)
                self.muestra_posterior()
                with self.assertRaises(ConnectionRefusedError):
                    self.codigo_desde_la_red("127.0.0.1")
                p.send_signal(signal.SIGTERM)
                self.comprobar_cierre(p)
                self.assertEqual(p.stdout.read(), "")

    def test_no_arranca_con_una_red_no_valida(self):
        p = self.lanzar(VIGILANCIA + '[red]\nabierta = "true"\n')
        self.assertNotEqual(p.wait(30), 0)
        self.assertIn("«abierta»", self.errores())
        self.assertNotIn("Traceback", self.errores())
        self.assertFalse(self.base.parent.exists())

    def cerrar_con_un_programa_atascado(self, configuracion):
        self.cambiar("configuracion.py", "CADA_INVENTARIO = 30 ", "CADA_INVENTARIO = 1 ")  # en cada ronda
        self.cambiar("__main__.py", "hilo.join(5)", "hilo.join(0.5)")  # no hace falta esperar tanto
        p, _ = self.arrancar(configuracion)
        self.muestra_posterior(self.muestra_posterior())
        pid = self.equipo.atascar("systemctl")
        self.assertTrue(vive(pid()))
        t = int(self.pedir("/api/estado")["t"])  # la muestra de la ronda atascada
        antes = self.en_disco()
        p.send_signal(signal.SIGTERM)
        self.assertEqual(p.wait(30), 0, self.errores())
        esperar(lambda: not vive(pid()) and not self.equipo.procesos(), 20)
        self.assertIn(t, self.en_disco())
        return t, antes

    def test_nativo_cierra_y_guarda_con_un_programa_atascado(self):
        t, antes = self.cerrar_con_un_programa_atascado(VIGILANCIA)
        self.assertNotIn(t, antes)

    def test_ssh_cierra_con_un_programa_atascado(self):
        t, antes = self.cerrar_con_un_programa_atascado(CON_DESTINO)
        self.assertIn(t, antes)

    def test_sin_destino_no_arranca_si_no_es_una_raspberry_pi(self):
        for nombre, modelo in [("otro equipo", "Orange Pi Zero\0"), ("sin modelo", None)]:
            with self.subTest(nombre):
                if modelo:
                    self.equipo.escribir("proc/device-tree/model", modelo)
                else:
                    (self.carpeta / "proc/device-tree/model").unlink()
                p = self.lanzar(VIGILANCIA)
                self.assertNotEqual(p.wait(30), 0)
                self.assertIn("destino_ssh", self.errores())
                self.assertNotIn("Traceback", self.errores())
                self.assertEqual(p.stdout.read(), "")
                self.assertFalse(self.base.parent.exists())
                self.assertFalse((self.carpeta / "ssh.log").exists())


if __name__ == "__main__":
    unittest.main()
