"""Raíz de composición: une el dominio con sus adaptadores y arranca."""
import signal
import threading

from . import configuracion as c
from .aplicacion.consultas import ConsultarEstado, ConsultarHistorico
from .aplicacion.vigilar import VigilarPi
from .dominio.vigilancia import Vigilancia
from .infraestructura.escritorio import NotificadorEscritorio
from .infraestructura.raspberry_ssh import RaspberryPorSSH
from .infraestructura.sqlite import BaseSQLite, MedicionesSQLite, SucesosSQLite
from .interfaz.web import crear_servidor


def main():
    try:
        conf = c.cargar()
    except c.ConfiguracionInvalida as e:
        raise SystemExit(str(e))
    politica = conf.politica
    base = BaseSQLite(c.BASE_DATOS)
    mediciones, sucesos = MedicionesSQLite(base), SucesosSQLite(base)
    vigilar = VigilarPi(
        RaspberryPorSSH(conf.destino_ssh, politica.discos, politica.servicios),
        Vigilancia(politica, mediciones.ultimo_arranque()),
        mediciones, sucesos, NotificadorEscritorio(),
        c.CADA, c.CADA_INVENTARIO, c.DIAS_HISTORICO)
    try:
        servidor = crear_servidor(c.PUERTO, ConsultarEstado(vigilar, sucesos, politica, c.CADA),
                                  ConsultarHistorico(mediciones))
    except OSError as e:
        raise SystemExit(f"No puedo usar el puerto {c.PUERTO} ({e.strerror}). ¿Ya está abierto piMonitor?")
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=servidor.shutdown).start())

    def recoger():
        try:
            vigilar.ejecutar()
        finally:  # si falla, se cierra todo: mejor que un panel con datos viejos
            servidor.shutdown()

    hilo = threading.Thread(target=recoger, daemon=True)
    hilo.start()
    print(f"piMonitor en http://127.0.0.1:{c.PUERTO}  (Ctrl+C para cerrar)", flush=True)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass
    vigilar.detener()
    hilo.join(5)


main()
