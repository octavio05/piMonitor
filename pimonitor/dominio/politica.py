"""Servicio de dominio: decide qué se considera un problema."""
from dataclasses import dataclass
from enum import Enum

from .inventario import Inventario
from .medicion import Medicion


class Nivel(Enum):
    OK = "ok"
    AVISO = "aviso"
    CRITICO = "critico"


@dataclass(frozen=True)
class Problema:
    clave: str
    nivel: Nivel
    texto: str


SIN_CONEXION = Problema("conexion", Nivel.CRITICO, "No puedo conectar con la Pi")


@dataclass(frozen=True)
class Politica:
    discos: tuple[str, ...]
    servicios: tuple[str, ...]
    contenedores: tuple[str, ...]
    fallos_conocidos: frozenset[str] = frozenset()
    temperatura_aviso: float = 75
    temperatura_critica: float = 80
    temperatura_vuelta: float = 72   # por debajo, el aviso se da por resuelto
    carga_aviso: float = 12          # el watchdog de la Pi reinicia con 24
    ram_minima: float = 80           # MB
    disco_aviso: int = 90            # %

    def revisar_medicion(self, m: Medicion, ya_caliente: bool = False) -> list[Problema]:
        p, l = [], m.lectura
        if l.temperatura >= (self.temperatura_vuelta if ya_caliente else self.temperatura_aviso):
            nivel = Nivel.CRITICO if l.temperatura >= self.temperatura_critica else Nivel.AVISO
            p.append(Problema("temperatura", nivel, f"Temperatura alta: {l.temperatura:.0f} °C"))
        if l.carga[0] >= self.carga_aviso:
            p.append(Problema("carga", Nivel.AVISO, f"Carga muy alta: {l.carga[0]:.1f}"))
        if l.ram_disponible < self.ram_minima:
            p.append(Problema("ram", Nivel.AVISO, f"Queda poca memoria: {l.ram_disponible:.0f} MB"))
        if m.tension_baja:
            p.append(Problema("tension", Nivel.CRITICO, "Alimentación insuficiente"))
        return p

    def revisar_inventario(self, i: Inventario) -> list[Problema]:
        p = []
        montados = {d.ruta: d for d in i.discos}
        for ruta in self.discos:
            if ruta not in montados:
                p.append(Problema(f"disco:{ruta}", Nivel.CRITICO, f"Disco no montado o sin respuesta: {ruta}"))
            elif montados[ruta].ocupado >= self.disco_aviso:
                p.append(Problema(f"disco:{ruta}", Nivel.AVISO,
                                  f"Disco casi lleno: {ruta} al {montados[ruta].ocupado} %"))
        for s in i.servicios:
            if not s.activo:
                p.append(Problema(f"servicio:{s.nombre}", Nivel.CRITICO, f"Servicio parado: {s.nombre}"))
        for u in i.unidades_fallidas:
            # Los servicios vigilados ya tienen su propio aviso.
            if not self.es_fallo_conocido(u) and u.removesuffix(".service") not in self.servicios:
                p.append(Problema(f"unidad:{u}", Nivel.AVISO, f"Ha fallado {u}"))
        if i.contenedores is None:
            p.append(Problema("docker", Nivel.AVISO, "Docker no responde"))
        else:
            en_marcha = {c.nombre for c in i.contenedores if c.en_marcha}
            p += [Problema(f"contenedor:{c}", Nivel.CRITICO, f"Contenedor parado: {c}")
                  for c in self.contenedores if c not in en_marcha]
        return p

    def es_fallo_conocido(self, unidad: str) -> bool:
        return unidad in self.fallos_conocidos

    def vigila_contenedor(self, nombre: str) -> bool:
        return nombre in self.contenedores
