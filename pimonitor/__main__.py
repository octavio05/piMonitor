"""Raíz de composición: une el dominio con sus adaptadores y arranca."""
import signal
import threading

from . import configuracion as c
from .aplicacion.consultas import ConsultarEstado, ConsultarHistorico
from .aplicacion.vigilar import VigilarPi
from .dominio.vigilancia import Vigilancia
from .infraestructura.escritorio import NotificadorEscritorio
from .infraestructura.raspberry import RaspberryNativa, RaspberryPorSSH, es_raspberry_pi
from .infraestructura.sqlite import BaseSQLite, MedicionesSQLite, SucesosSQLite
from .interfaz.web import crear_servidor


def main():
    try:
        conf = c.cargar()
    except c.ConfiguracionInvalida as e:
        raise SystemExit(str(e))
    politica = conf.politica
    if conf.destino_ssh:
        modo, cada_escritura = "SSH", 0
        pi = RaspberryPorSSH(conf.destino_ssh, politica.discos, politica.servicios)
    elif es_raspberry_pi():
        modo, cada_escritura = "Nativo", c.CADA_ESCRITURA_NATIVO
        pi = RaspberryNativa(politica.discos, politica.servicios)
    else:
        raise SystemExit("Sin «destino_ssh», piMonitor lee los datos de este equipo, pero no es una Raspberry Pi.\n"
                         f"Para vigilarla por SSH, indica en la sección [conexion] de {c.ARCHIVO}:\n"
                         'destino_ssh = "usuario@192.168.1.10"')
    base = BaseSQLite(c.BASE_DATOS)
    mediciones, sucesos = MedicionesSQLite(base, cada_escritura), SucesosSQLite(base)
    vigilar = VigilarPi(
        pi,
        Vigilancia(politica, mediciones.ultimo_arranque()),
        mediciones, sucesos, NotificadorEscritorio(),
        c.CADA, c.CADA_INVENTARIO, c.DIAS_HISTORICO)
    try:
        servidor = crear_servidor(c.PUERTO, ConsultarEstado(vigilar, sucesos, politica, c.CADA),
                                  ConsultarHistorico(mediciones), conf.red_abierta)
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
    try:
        print(f"piMonitor en http://127.0.0.1:{c.PUERTO}  (modo {modo}; Ctrl+C para cerrar)", flush=True)
        if conf.red_abierta:
            print(f"Desde la red local: http://<IP de este equipo>:{c.PUERTO}", flush=True)
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        vigilar.detener()
        try:
            hilo.join(5)
        finally:  # aunque se pulse Ctrl+C otra vez
            pi.cerrar()  # si el hilo sigue esperando a la Pi, lo libera
            hilo.join(2)
            mediciones.volcar()


main()
