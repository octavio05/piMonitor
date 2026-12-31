"""Servidor web, sin autenticación. Solo es accesible desde el equipo donde se ejecuta, salvo que se
abra a la red local."""
import ipaddress
import json
import socket
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from ..aplicacion.consultas import ConsultarEstado, ConsultarHistorico

PANEL = Path(__file__).with_name("panel.html")


def crear_servidor(puerto: int, estado: ConsultarEstado, historico: ConsultarHistorico,
                   red_abierta: bool = False) -> ThreadingHTTPServer:
    nombres = {"127.0.0.1", "localhost"}
    if red_abierta:
        nombres |= _nombres_del_equipo()

    def host_permitido(host: str) -> bool:
        nombre, _, puerto_pedido = host.lower().rpartition(":")
        # Para leer el panel, una web ajena necesita que su propio dominio apunte a este equipo
        # (DNS rebinding). Con una IP escrita tal cual no puede hacerlo: cualquiera es segura.
        return puerto_pedido == str(puerto) and (nombre in nombres or red_abierta and _es_ipv4(nombre))

    class Manejador(BaseHTTPRequestHandler):
        timeout = 10  # segundos: corta las conexiones inactivas

        def do_GET(self):
            # Rechaza las IP públicas, por si se abriera el puerto en el router.
            if (ipaddress.ip_address(self.client_address[0]).is_global
                    or not host_permitido(self.headers.get("Host", ""))):
                return self._enviar(403, "text/plain; charset=utf-8", "Prohibido".encode())
            url = urlparse(self.path)
            if url.path == "/":
                return self._enviar(200, "text/html; charset=utf-8", PANEL.read_bytes())
            if url.path == "/api/estado":
                return self._json(estado.ejecutar())
            if url.path == "/api/historico":
                try:
                    datos = historico.ejecutar(parse_qs(url.query).get("rango", ["1h"])[0])
                except KeyError:
                    return self._enviar(400, "text/plain; charset=utf-8", "Rango no válido".encode())
                return self._json(asdict(datos))
            self._enviar(404, "text/plain; charset=utf-8", "No existe".encode())

        def _json(self, datos):
            self._enviar(200, "application/json", json.dumps(datos).encode())

        def _enviar(self, codigo, tipo, cuerpo):
            try:
                self.send_response(codigo)
                self.send_header("Content-Type", tipo)
                self.send_header("Content-Length", str(len(cuerpo)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Frame-Options", "DENY")
                self.end_headers()
                self.wfile.write(cuerpo)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, *_):
            pass

    # Con la red abierta escucha en todas: sigue valiendo 127.0.0.1 y puede arrancar antes de tener IP.
    servidor = ThreadingHTTPServer(("0.0.0.0" if red_abierta else "127.0.0.1", puerto), Manejador)
    servidor.daemon_threads = True
    return servidor


def _nombres_del_equipo() -> set[str]:
    nombre = socket.gethostname().lower()
    corto = nombre.partition(".")[0]
    if corto in ("", "localhost"):  # no identifica a este equipo en la red
        return set()
    return {nombre, f"{corto}.local"}


def _es_ipv4(texto: str) -> bool:
    try:
        ipaddress.IPv4Address(texto)
    except ValueError:
        return False
    return True
