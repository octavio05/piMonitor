"""Consultas de solo lectura para el panel (sin pasar por el agregado)."""
import time
from dataclasses import dataclass
from typing import Protocol

from ..dominio.energia import EstadoEnergia
from ..dominio.politica import Politica
from ..dominio.puertos import RepositorioSucesos
from .vigilar import VigilarPi


@dataclass(frozen=True)
class Historico:
    desde: int
    hasta: int
    tramo: int  # segundos que resume cada fila
    columnas: tuple[str, ...]
    filas: list[tuple]


class LectorHistorico(Protocol):
    def resumir(self, desde: int, hasta: int, tramo: int) -> Historico: ...


class ConsultarHistorico:
    RANGOS = {"15m": (900, 5), "1h": (3600, 15), "6h": (21600, 60),
              "24h": (86400, 300), "7d": (604800, 1800)}

    def __init__(self, lector: LectorHistorico):
        self._lector = lector

    def ejecutar(self, rango: str) -> Historico:
        """Lanza KeyError si el rango no existe."""
        duracion, tramo = self.RANGOS[rango]
        ahora = int(time.time())
        return self._lector.resumir(ahora - duracion, ahora, tramo)


class ConsultarEstado:
    def __init__(self, vigilar: VigilarPi, sucesos: RepositorioSucesos, politica: Politica, cada: float):
        self._vigilar, self._sucesos, self._politica, self._cada = vigilar, sucesos, politica, cada

    def ejecutar(self) -> dict:
        s, p = self._vigilar.situacion, self._politica
        return {
            "conectado": s.medicion is not None and s.error is None,
            "error": s.error,
            "cada": self._cada,
            "t": s.medicion and s.medicion.momento,
            "medicion": s.medicion and self._medicion(s.medicion),
            "inventario": s.inventario and self._inventario(s.inventario),
            "problemas": [{"nivel": x.nivel.value, "texto": x.texto} for x in s.problemas],
            "sucesos": [{"t": x.momento, "nivel": x.nivel.value, "texto": x.texto}
                        for x in self._sucesos.ultimos(30)],
            "limites": {"temp": p.temperatura_aviso, "critica": p.temperatura_critica, "disco": p.disco_aviso},
            "leyenda_energia": [{"texto": x.texto, "cuando": x.cuando} for x in EstadoEnergia],
        }

    @staticmethod
    def _medicion(m) -> dict:
        l = m.lectura
        return {"temp": l.temperatura, "carga": l.carga, "encendida": l.encendida, "energia": m.energia.texto,
                "cpu": m.cpu, "espera": m.espera, "bajada": m.bajada, "subida": m.subida,
                "ram": m.ram_en_uso, "ram_total": l.ram_total, "ram_disponible": l.ram_disponible,
                "swap": m.swap_en_uso, "swap_total": l.swap_total,
                "swap_ocupada": m.swap_ocupada, "swap_en_ram": l.swap_en_ram, "swap_en_sd": l.swap_en_sd}

    def _inventario(self, i) -> dict:
        contenedores = i.contenedores and sorted(
            ({"nombre": c.nombre, "en_marcha": c.en_marcha, "detalle": c.detalle,
              "vigilado": self._politica.vigila_contenedor(c.nombre)} for c in i.contenedores),
            key=lambda c: (not c["vigilado"], c["nombre"]))
        return {
            "discos": [{"ruta": d.ruta, "libre": d.libre_gb, "ocupado": d.ocupado} for d in i.discos],
            "servicios": [{"nombre": s.nombre, "activo": s.activo, "estado": s.estado} for s in i.servicios],
            "fallos": [{"nombre": u, "conocido": self._politica.es_fallo_conocido(u)} for u in i.unidades_fallidas],
            "contenedores": contenedores,
        }
