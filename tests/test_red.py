"""Acceso opcional al panel desde la red local, sin contraseña.

Las IP de origen se simulan. Las conexiones reales no salen de este equipo: 127.0.0.2 solo
contesta si el servidor escucha en todas las direcciones, así que hace el papel de la IP de red.
"""
import http.client
import json
import shutil
import socket
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

from pimonitor.aplicacion.consultas import ConsultarEstado, ConsultarHistorico
from pimonitor.aplicacion.vigilar import VigilarPi
from pimonitor.dominio.vigilancia import Vigilancia
from pimonitor.infraestructura.sqlite import BaseSQLite, MedicionesSQLite, SucesosSQLite
from pimonitor.interfaz.web import PANEL, crear_servidor

from .test_despliegue import CONFIGURACION, URL, BaseDespliegue
from .test_dominio import POLITICA, SANO, medir

IP, EQUIPO = "192.168.1.10", "raspberrypi"
OTRA_IP = "127.0.0.2"
RUTAS = ("/", "/api/estado", "/api/historico?rango=15m")
PROHIBIDO = (403, "Prohibido")


class ServidorDePrueba:
    """Servidor y SQLite reales; solo la Pi es un doble. Se combina con TestCase."""

    def abrir(self, red_abierta=None, equipo=EQUIPO):
        """Con red_abierta None, llama a crear_servidor como antes de existir [red]."""
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        base = BaseSQLite(Path(carpeta.name) / "prueba.db")
        mediciones, sucesos = MedicionesSQLite(base), SucesosSQLite(base)
        pi = Mock(**{"inventariar.return_value": SANO, "leer.return_value": medir().lectura})
        vigilar = VigilarPi(pi, Vigilancia(POLITICA), mediciones, sucesos, Mock(), 5, 30, 30)
        self.assertTrue(vigilar.paso())
        # El puerto forma parte de la cabecera Host permitida: hay que conocerlo antes.
        with socket.socket() as s:
            s.bind(("", 0))
            self.puerto = s.getsockname()[1]
        opcional = [] if red_abierta is None else [red_abierta]
        # http.server también busca el nombre del equipo, con getfqdn: aquí no debe consultar el DNS.
        with (patch("pimonitor.interfaz.web.socket.gethostname", return_value=equipo),
              patch("http.server.socket.getfqdn", return_value=equipo)):
            self.servidor = crear_servidor(self.puerto, ConsultarEstado(vigilar, sucesos, POLITICA, 5),
                                           ConsultarHistorico(mediciones), *opcional)
        self.addCleanup(self.servidor.server_close)
        self.origen = None  # si se indica, el servidor cree que el cliente tiene esta IP
        aceptar = self.servidor.get_request

        def aceptar_con_origen():
            conexion, (ip, puerto) = aceptar()
            return conexion, (self.origen or ip, puerto)

        self.servidor.get_request = aceptar_con_origen
        hilo = threading.Thread(target=self.servidor.serve_forever, args=(0.05,))
        hilo.start()
        self.addCleanup(hilo.join)
        self.addCleanup(self.servidor.shutdown)

    def pedir(self, ruta, host, destino="127.0.0.1", metodo="GET"):
        """Con host None no envía la cabecera Host."""
        with closing(http.client.HTTPConnection(destino, self.puerto, timeout=5)) as c:
            c.putrequest(metodo, ruta, skip_host=True)
            if host is not None:
                c.putheader("Host", host)
            c.endheaders()
            r = c.getresponse()
            self.assertIsNone(r.getheader("WWW-Authenticate"))
            return r.status, r.read().decode()

    def comprobar_panel(self, host, destino="127.0.0.1"):
        """Las tres rutas responden con su contenido."""
        self.assertEqual(self.pedir("/", host, destino), (200, PANEL.read_text(encoding="utf-8")))
        codigo, cuerpo = self.pedir("/api/estado", host, destino)
        self.assertEqual((codigo, json.loads(cuerpo)["conectado"]), (200, True))
        codigo, cuerpo = self.pedir("/api/historico?rango=15m", host, destino)
        self.assertEqual((codigo, len(json.loads(cuerpo)["filas"])), (200, 1))

    def comprobar_prohibido(self, host):
        for ruta in (*RUTAS, "/no-existe"):
            with self.subTest(host=host, ruta=ruta):
                self.assertEqual(self.pedir(ruta, host), PROHIBIDO)


class PruebasRedCerrada(ServidorDePrueba, unittest.TestCase):
    """Criterio 1: sin [red] o con abierta = false."""

    def test_escucha_solo_en_este_equipo(self):
        for red_abierta in (None, False):
            with self.subTest(red_abierta=red_abierta):
                self.abrir(red_abierta)
                self.assertEqual(self.servidor.server_address, ("127.0.0.1", self.puerto))
                with self.assertRaises(ConnectionRefusedError):
                    self.pedir("/", f"127.0.0.1:{self.puerto}", OTRA_IP)

    def test_solo_admite_los_nombres_locales(self):
        for red_abierta in (None, False):
            self.abrir(red_abierta)
            for nombre in ("127.0.0.1", "localhost", "LocalHost"):
                with self.subTest(nombre, red_abierta=red_abierta):
                    self.comprobar_panel(f"{nombre}:{self.puerto}")
            for nombre in (IP, OTRA_IP, "0.0.0.0", EQUIPO, f"{EQUIPO}.local"):
                self.comprobar_prohibido(f"{nombre}:{self.puerto}")
            self.comprobar_prohibido("127.0.0.1")


class PruebasRedAbierta(ServidorDePrueba, unittest.TestCase):
    def setUp(self):
        self.abrir(True)

    def test_el_panel_se_abre_desde_la_red_sin_contrasena(self):
        """Criterio 2: con cualquier IPv4, localhost y el nombre del equipo, sin distinguir mayúsculas."""
        self.assertEqual(self.servidor.server_address, ("0.0.0.0", self.puerto))
        self.origen = "192.168.1.50"
        for nombre in (IP, "192.168.1.11", OTRA_IP, "10.0.0.1", "0.0.0.0", "255.255.255.255", "8.8.8.8",
                       "localhost", "LOCALHOST", "raspberrypi", "RaspberryPi", "raspberrypi.local", "RASPBERRYPI.Local"):
            with self.subTest(nombre):
                self.comprobar_panel(f"{nombre}:{self.puerto}", OTRA_IP)

    def test_las_demas_respuestas_no_cambian(self):
        host = f"{IP}:{self.puerto}"
        self.assertEqual(self.pedir("/api/historico?rango=nada", host), (400, "Rango no válido"))
        self.assertEqual(self.pedir("/no-existe", host), (404, "No existe"))

    def test_es_de_solo_lectura(self):
        """No hay contraseña: ningún método que pueda modificar algo está disponible."""
        for metodo in ("POST", "PUT", "PATCH", "DELETE"):
            with self.subTest(metodo):
                self.assertEqual(self.pedir("/api/estado", f"{IP}:{self.puerto}", metodo=metodo)[0], 501)

    def test_rechaza_nombres_ajenos(self):
        """Criterio 3: una web ajena no puede leer el panel apuntando su dominio a este equipo."""
        for nombre in ("web-mala.com", "192.168.1.10.web-mala.com", "192-168-1-10.web-mala.com", "web-mala.192.168.1.10",
                       "raspberrypi.web-mala.com", "raspberrypi.local.web-mala.com", "web-mala.raspberrypi.local",
                       "raspberrypi2", "raspberrypi.lan", "localhost.web-mala.com", ".local", "local",
                       "usuario@192.168.1.10", "http://192.168.1.10"):
            self.comprobar_prohibido(f"{nombre}:{self.puerto}")

    def test_rechaza_ip_mal_formadas_e_ipv6(self):
        """Criterio 3."""
        for nombre in ("256.1.1.1", "192.168.1", "192.168.1.10.5", "192.168.1.", ".192.168.1.10", "192.168.1.10.",
                       "192.168.01.10", "192.168.1.-1", "192.168.1.0/24", "192.168.1.x", "0xc0.168.1.10", "3232235786",
                       "192.168.1.1\u00b2", "[::1]", "::1", "[::ffff:192.168.1.10]", "::ffff:192.168.1.10"):
            self.comprobar_prohibido(f"{nombre}:{self.puerto}")

    def test_exige_la_cabecera_y_el_puerto_exacto(self):
        """Criterio 3."""
        p = self.puerto
        for host in (None, "", ":", f":{p}", str(p)):
            self.comprobar_prohibido(host)
        for nombre in (IP, "127.0.0.1", "localhost", EQUIPO, f"{EQUIPO}.local"):
            for resto in ("", ":", ":80", f":{p + 1}", f":{p}0", f":0{p}", f":+{p}", f":{p}:{p}", f":{p}.web-mala.com"):
                self.comprobar_prohibido(nombre + resto)

    def test_rechaza_clientes_con_ip_publica(self):
        """Criterio 4. Incluye las direcciones contiguas a cada intervalo admitido."""
        for self.origen in ("8.8.8.8", "1.1.1.1", "9.255.255.255", "11.0.0.0", "100.63.255.255", "100.128.0.0",
                            "126.255.255.255", "128.0.0.1", "172.15.255.255", "172.32.0.0",
                            "192.167.255.255", "192.169.0.0"):
            for nombre in (IP, "127.0.0.1", EQUIPO):
                with self.subTest(origen=self.origen):
                    self.comprobar_prohibido(f"{nombre}:{self.puerto}")

    def test_admite_clientes_locales(self):
        """Criterio 4. Primera y última dirección de cada intervalo."""
        for self.origen in ("10.0.0.0", "10.255.255.255", "172.16.0.0", "172.31.255.255",
                            "192.168.0.0", "192.168.255.255", "127.0.0.1", "127.255.255.255",
                            "100.64.0.0", "100.127.255.255"):
            with self.subTest(origen=self.origen):
                self.comprobar_panel(f"{IP}:{self.puerto}")

    def test_una_ip_local_no_libra_de_comprobar_el_host(self):
        self.origen = "192.168.1.50"
        self.comprobar_prohibido(f"web-mala.com:{self.puerto}")

    def test_el_tunel_sigue_funcionando(self):
        """Criterio 4: el túnel SSH llega desde loopback con el Host del navegador."""
        for nombre in ("127.0.0.1", "localhost"):
            with self.subTest(nombre):
                self.comprobar_panel(f"{nombre}:{self.puerto}")


class PruebasNombreDelEquipo(ServidorDePrueba, unittest.TestCase):
    """Criterio 2: el nombre del equipo tal cual y su primera etiqueta con «.local»."""

    def comprobar(self, equipo, admitidos, rechazados):
        self.abrir(True, equipo)
        for nombre in ("localhost", IP, *admitidos):
            with self.subTest(equipo=equipo, admitido=nombre):
                self.comprobar_panel(f"{nombre}:{self.puerto}")
        for nombre in rechazados:
            self.comprobar_prohibido(f"{nombre}:{self.puerto}")

    def test_simple_con_mayusculas(self):
        self.comprobar("MiPi", ["mipi", "MiPi", "mipi.local"], ["mipi.lan", EQUIPO, f"{EQUIPO}.local"])

    def test_con_dominio(self):
        self.comprobar("mipi.casa.lan", ["mipi.casa.lan", "MIPI.CASA.LAN", "mipi.local"],
                       ["casa.lan", "mipi.casa.lan.local", "otro.casa.lan"])

    def test_acabado_en_local(self):
        self.comprobar("mipi.local", ["mipi.local"], ["mipi.local.local"])

    def test_localhost_o_vacio_no_admiten_nada_mas(self):
        for equipo in ("localhost", ""):
            self.comprobar(equipo, [], ["", ".local", "localhost.local", "web-mala.com"])


class PruebasConexionesInactivas(ServidorDePrueba, unittest.TestCase):
    def setUp(self):
        self.abrir(True)

    def test_el_limite_es_de_diez_segundos(self):
        self.assertEqual(self.servidor.RequestHandlerClass.timeout, 10)

    def test_corta_las_conexiones_inactivas(self):
        self.servidor.RequestHandlerClass.timeout = 0.2  # la clase es propia de este servidor
        for nombre, enviado in [("sin enviar nada", b""), ("petición a medias", b"GET / HT"),
                                ("cabeceras a medias", b"GET / HTTP/1.1\r\nHost: 192.168")]:
            with self.subTest(nombre), socket.create_connection(("127.0.0.1", self.puerto), 5) as s:
                s.sendall(enviado)
                self.assertEqual(s.recv(100), b"")  # si no la corta, falla a los 5 s
        self.comprobar_panel(f"{IP}:{self.puerto}")

    def test_una_conexion_inactiva_no_bloquea_a_las_demas(self):
        with socket.create_connection(("127.0.0.1", self.puerto), 5):
            self.comprobar_panel(f"{IP}:{self.puerto}")


@unittest.skipUnless(shutil.which("curl"), "necesita curl")
class PruebasDespliegueConRed(ServidorDePrueba, BaseDespliegue):
    def test_activar_funciona_con_la_red_abierta(self):
        """Criterio 4: `activar.sh` lee [red] y consulta con curl el servidor de verdad."""
        self.abrir(True)
        # El curl de verdad, con las opciones de activar.sh; solo cambia el puerto.
        self.programa("curl", f'''n=$#
while [ "$n" -gt 0 ]; do
    a=$1; shift; n=$((n - 1))
    [ "$a" != {URL} ] || a=http://127.0.0.1:{self.puerto}/api/estado
    set -- "$@" "$a"
done
exec {shutil.which("curl")} "$@"''')
        self.desplegar("v1", configuracion=CONFIGURACION + '[red]\nabierta = true\n')


if __name__ == "__main__":
    unittest.main()
