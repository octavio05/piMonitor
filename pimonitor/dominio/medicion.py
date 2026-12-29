"""Objetos de valor: lo que se observa en la Pi en un instante."""
from dataclasses import dataclass

from .energia import EstadoEnergia


@dataclass(frozen=True)
class Lectura:
    """Datos en bruto de la Pi. CPU y red son contadores acumulados."""
    temperatura: float                    # °C
    carga: tuple[float, float, float]     # 1, 5 y 15 minutos
    encendida: float                      # segundos desde el arranque
    cpu_total: int
    cpu_inactiva: int
    cpu_espera: int
    ram_total: float                      # MB
    ram_disponible: float
    swap_total: float
    swap_libre: float
    bytes_recibidos: int | None = None
    bytes_enviados: int | None = None
    energia: int | None = None            # bits de `vcgencmd get_throttled`
    swap_en_ram: float | None = None      # MB que ocupa la swap comprimida en la RAM
    swap_en_sd: float | None = None       # MB de la swap trasladados a la tarjeta SD


@dataclass(frozen=True)
class Medicion:
    """Una lectura ya interpretada: porcentajes y velocidades."""
    momento: float
    lectura: Lectura
    cpu: float | None = None              # %
    espera: float | None = None           # % del tiempo esperando al disco
    bajada: float | None = None           # MB/s
    subida: float | None = None

    @classmethod
    def desde(cls, lectura: Lectura, anterior: Lectura | None, momento: float) -> "Medicion":
        # Se usa el reloj de la Pi: el del PC no cuenta el tiempo suspendido.
        segundos = lectura.encendida - anterior.encendida if anterior else 0
        if segundos <= 0:  # primera lectura, o la Pi se ha reiniciado
            return cls(momento, lectura)
        cpu = espera = bajada = subida = None
        total = lectura.cpu_total - anterior.cpu_total
        if total > 0:
            en_espera = lectura.cpu_espera - anterior.cpu_espera
            inactiva = lectura.cpu_inactiva - anterior.cpu_inactiva
            espera = max(0.0, 100 * en_espera / total)
            cpu = max(0.0, 100 * (total - inactiva - en_espera) / total)
        if None not in (lectura.bytes_recibidos, anterior.bytes_recibidos):
            bajada = max(0.0, (lectura.bytes_recibidos - anterior.bytes_recibidos) / segundos / 1e6)
            subida = max(0.0, (lectura.bytes_enviados - anterior.bytes_enviados) / segundos / 1e6)
        return cls(momento, lectura, cpu, espera, bajada, subida)

    @property
    def ram_en_uso(self) -> float:
        return self.lectura.ram_total - self.lectura.ram_disponible

    @property
    def swap_en_uso(self) -> float:
        return self.lectura.swap_total - self.lectura.swap_libre

    @property
    def swap_ocupada(self) -> float | None:
        """Lo que ocupan de verdad los datos en swap, una vez comprimidos."""
        l = self.lectura
        return None if None in (l.swap_en_ram, l.swap_en_sd) else l.swap_en_ram + l.swap_en_sd

    @property
    def arranque(self) -> float:
        return self.momento - self.lectura.encendida

    @property
    def energia(self) -> EstadoEnergia:
        return EstadoEnergia.desde(self.lectura.energia)

    @property
    def tension_baja(self) -> bool:
        return self.energia is EstadoEnergia.TENSION_BAJA
