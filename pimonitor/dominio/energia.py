"""Estado de la alimentación y los frenos de la CPU, según `vcgencmd get_throttled`."""
from enum import Enum


class EstadoEnergia(Enum):
    """De mayor a menor prioridad: si se cumplen varios, cuenta el primero."""
    TENSION_BAJA = (0x1, "▲ Tensión baja ahora",
                    "Le falta corriente en este momento (menos de unos 4,63 V)")
    CPU_FRENADA = (0xE, "▲ CPU frenada ahora",
                   "La Pi está limitando su velocidad, normalmente por calor, desde unos 80 °C")
    HUBO_TENSION_BAJA = (0x10000, "Hubo tensión baja desde el arranque",
                         "Le faltó corriente en algún momento, pero ya no")
    HUBO_CPU_FRENADA = (0xE0000, "La CPU se frenó desde el arranque",
                        "Se frenó en algún momento, pero ya no")
    NORMAL = (0, "Sin frenos ni tensión baja",
              "No ha ocurrido nada de lo anterior desde que se encendió")
    DESCONOCIDO = (None, "Estado de alimentación desconocido",
                   "La Pi no ha dado ese dato")

    def __init__(self, mascara: int | None, texto: str, cuando: str):
        self.mascara, self.texto, self.cuando = mascara, texto, cuando

    @classmethod
    def desde(cls, bits: int | None) -> "EstadoEnergia":
        if bits is None:
            return cls.DESCONOCIDO
        return next((e for e in cls if e.mascara and bits & e.mascara), cls.NORMAL)
