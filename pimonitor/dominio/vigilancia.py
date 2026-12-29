"""Agregado raíz: los avisos abiertos y los sucesos que producen."""
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from .inventario import Inventario
from .medicion import Medicion
from .politica import SIN_CONEXION, Nivel, Politica, Problema


@dataclass(frozen=True)
class Suceso:
    """Evento de dominio: algo que ha pasado y merece contarse."""
    momento: float
    nivel: Nivel
    texto: str


class Origen(Enum):
    """De dónde sale un problema y cuántas lecturas seguidas lo confirman."""
    MEDICION = 3
    INVENTARIO = 2
    CONEXION = 1


class Vigilancia:
    """Abre o cierra un aviso solo si se confirma, para no avisar por un pico."""
    MARGEN_REINICIO = 60       # segundos de diferencia tolerada entre relojes
    ESPERA_SIN_CONEXION = 30   # segundos

    def __init__(self, politica: Politica, ultimo_arranque: float | None = None):
        self._politica = politica
        self._arranque = ultimo_arranque
        self._abiertos: dict[str, Problema] = {}
        self._pendientes: dict[str, int] = {}
        self._origen: dict[str, Origen] = {}

    @property
    def abiertos(self) -> tuple[Problema, ...]:
        return tuple(self._abiertos.values())

    def anotar_medicion(self, m: Medicion) -> list[Suceso]:
        sucesos = self._contrastar(Origen.CONEXION, [], m.momento)
        if self._arranque is not None and m.arranque > self._arranque + self.MARGEN_REINICIO:
            hora = datetime.fromtimestamp(m.arranque).strftime("%H:%M")
            sucesos.append(Suceso(m.momento, Nivel.AVISO, f"La Pi se ha reiniciado a las {hora}"))
        self._arranque = m.arranque
        problemas = self._politica.revisar_medicion(m, "temperatura" in self._abiertos)
        return sucesos + self._contrastar(Origen.MEDICION, problemas, m.momento)

    def anotar_inventario(self, i: Inventario, momento: float) -> list[Suceso]:
        return self._contrastar(Origen.INVENTARIO, self._politica.revisar_inventario(i), momento)

    def anotar_sin_conexion(self, segundos: float, momento: float) -> list[Suceso]:
        if segundos < self.ESPERA_SIN_CONEXION:
            return []
        return self._contrastar(Origen.CONEXION, [SIN_CONEXION], momento)

    def _contrastar(self, origen: Origen, problemas: Iterable[Problema], momento: float) -> list[Suceso]:
        actuales = {p.clave: p for p in problemas}
        claves = [k for k, o in self._origen.items() if o is origen and k not in actuales]
        sucesos = []
        for clave in claves + list(actuales):
            self._origen[clave] = origen
            problema = actuales.get(clave)
            if (problema is not None) == (clave in self._abiertos):
                self._pendientes.pop(clave, None)
                if problema:
                    self._abiertos[clave] = problema  # texto y nivel al día
                continue
            self._pendientes[clave] = self._pendientes.get(clave, 0) + 1
            if self._pendientes[clave] < origen.value:
                continue
            del self._pendientes[clave]
            if problema:
                self._abiertos[clave] = problema
                sucesos.append(Suceso(momento, problema.nivel, problema.texto))
            else:
                resuelto = self._abiertos.pop(clave)
                sucesos.append(Suceso(momento, Nivel.OK, f"Resuelto: {resuelto.texto}"))
        return sucesos
