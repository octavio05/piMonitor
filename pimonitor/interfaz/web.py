"""Servidor web, accesible solo desde el equipo donde se ejecuta."""
import json
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from ..aplicacion.consultas import ConsultarEstado, ConsultarHistorico

PANEL = Path(__file__).with_name("panel.html")


def crear_servidor(puerto: int, estado: ConsultarEstado, historico: ConsultarHistorico) -> ThreadingHTTPServer:
    permitidos = {f"127.0.0.1:{puerto}", f"localhost:{puerto}"}

    class Manejador(BaseHTTPRequestHandler):
        def do_GET(self):
            # Rechaza otros nombres de host: evita que una web ajena lea el panel.
            if self.headers.get("Host") not in permitidos:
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

    servidor = ThreadingHTTPServer(("127.0.0.1", puerto), Manejador)
    servidor.daemon_threads = True
    return servidor
