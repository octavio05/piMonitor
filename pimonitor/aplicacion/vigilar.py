"""Caso de uso: vigilar la Pi de forma continua."""
import threading
import time
from dataclasses import dataclass

from ..dominio.inventario import Inventario
from ..dominio.medicion import Medicion
from ..dominio.politica import Problema
from ..dominio.puertos import (Notificador, PiInaccesible, RaspberryPi,
                               RepositorioMediciones, RepositorioSucesos)
from ..dominio.vigilancia import Suceso, Vigilancia


@dataclass(frozen=True)
class Situacion:
    """Foto inmutable de lo último que se sabe de la Pi."""
    medicion: Medicion | None = None
    inventario: Inventario | None = None
    error: str | None = None
    problemas: tuple[Problema, ...] = ()


class VigilarPi:
    REINTENTO = 10
    DIA = 86400

    def __init__(self, pi: RaspberryPi, vigilancia: Vigilancia, mediciones: RepositorioMediciones,
                 sucesos: RepositorioSucesos, notificador: Notificador,
                 cada: float, cada_inventario: float, dias_historico: int):
        self._pi, self._vigilancia = pi, vigilancia
        self._mediciones, self._sucesos, self._notificador = mediciones, sucesos, notificador
        self._cada, self._cada_inventario, self._dias = cada, cada_inventario, dias_historico
        self._parar = threading.Event()
        self._anterior = None
        self._proximo_inventario = self._proxima_limpieza = 0.0
        self._ultimo_contacto = time.monotonic()
        self.situacion = Situacion()

    def ejecutar(self) -> None:
        try:
            while not self._parar.is_set():
                inicio = time.monotonic()
                espera = self._cada if self.paso() else self.REINTENTO
                self._parar.wait(max(0.5, espera - (time.monotonic() - inicio)))
        finally:
            self._pi.desconectar()

    def detener(self) -> None:
        self._parar.set()

    def paso(self) -> bool:
        """Hace una ronda y dice si la Pi ha contestado."""
        inventario = self.situacion.inventario
        try:
            lectura = self._pi.leer()
            medicion = Medicion.desde(lectura, self._anterior, time.time())
            self._anterior = lectura
            self._mediciones.guardar(medicion)
            self._difundir(self._vigilancia.anotar_medicion(medicion))
            self._publicar(medicion, inventario)
            if time.monotonic() >= self._proximo_inventario:
                inventario = self._pi.inventariar()
                self._proximo_inventario = time.monotonic() + self._cada_inventario - 1
                self._difundir(self._vigilancia.anotar_inventario(inventario, time.time()))
                self._publicar(medicion, inventario)
        except PiInaccesible as e:
            self._pi.desconectar()
            sin_contacto = time.monotonic() - self._ultimo_contacto
            self._difundir(self._vigilancia.anotar_sin_conexion(sin_contacto, time.time()))
            self._publicar(self.situacion.medicion, inventario, str(e))
            return False
        self._ultimo_contacto = time.monotonic()
        self._limpiar()
        return True

    def _publicar(self, medicion, inventario, error=None) -> None:
        self.situacion = Situacion(medicion, inventario, error, self._vigilancia.abiertos)

    def _difundir(self, sucesos: list[Suceso]) -> None:
        for s in sucesos:
            self._sucesos.guardar(s)
            self._notificador.avisar(s)

    def _limpiar(self) -> None:
        if time.monotonic() < self._proxima_limpieza:
            return
        self._proxima_limpieza = time.monotonic() + self.DIA
        limite = time.time() - self._dias * self.DIA
        self._mediciones.borrar_anteriores(limite)
        self._sucesos.borrar_anteriores(limite)
