"""Objetos de valor: discos, servicios y contenedores de la Pi."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Disco:
    ruta: str
    total_gb: float
    libre_gb: float
    ocupado: int  # %


@dataclass(frozen=True)
class Servicio:
    nombre: str
    estado: str

    @property
    def activo(self) -> bool:
        return self.estado == "active"


@dataclass(frozen=True)
class Contenedor:
    nombre: str
    estado: str
    detalle: str = ""

    @property
    def en_marcha(self) -> bool:
        return self.estado == "running"


@dataclass(frozen=True)
class Inventario:
    discos: tuple[Disco, ...]
    servicios: tuple[Servicio, ...]
    unidades_fallidas: tuple[str, ...]
    contenedores: tuple[Contenedor, ...] | None  # None: Docker no ha contestado
