"""Ajustes del programa. Los datos propios de cada instalación están en `configuracion.toml`, fuera de git."""
import tomllib
from dataclasses import dataclass
from pathlib import Path

from .dominio.politica import Politica

RAIZ = Path(__file__).resolve().parent.parent
ARCHIVO = RAIZ / "configuracion.toml"
PUERTO = 8765
CADA = 5                # segundos: temperatura, CPU, memoria y red
CADA_INVENTARIO = 30    # segundos: discos, servicios y contenedores
DIAS_HISTORICO = 30
CADA_ESCRITURA_NATIVO = 60  # segundos: agrupa el histórico para no desgastar la tarjeta SD
BASE_DATOS = RAIZ / "datos" / "historico.db"

LISTAS = ("discos", "servicios", "contenedores", "fallos_conocidos")


class ConfiguracionInvalida(Exception):
    pass


@dataclass(frozen=True)
class Configuracion:
    destino_ssh: str | None  # None: piMonitor se ejecuta en la propia Pi
    politica: Politica
    red_abierta: bool = False  # False: el panel solo se abre desde este equipo


def cargar(ruta: Path = ARCHIVO) -> Configuracion:
    """Lanza ConfiguracionInvalida, con un mensaje para el usuario, si falta algo o no es válido."""
    try:
        with open(ruta, "rb") as f:
            datos = tomllib.load(f)
    except FileNotFoundError:
        raise ConfiguracionInvalida(
            f"Falta {ruta}. Copia configuracion.ejemplo.toml con ese nombre y pon tus datos.") from None
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        raise ConfiguracionInvalida(f"No puedo leer {ruta}: {e}") from None

    _comprobar_claves(datos, ("vigilancia",), "el archivo", opcionales=("conexion", "red"))
    conexion, vigilancia = datos.get("conexion", {}), datos["vigilancia"]
    _comprobar_claves(conexion, (), "[conexion]", opcionales=("destino_ssh",))
    _comprobar_claves(vigilancia, LISTAS, "[vigilancia]")

    destino = conexion.get("destino_ssh", "")
    # Con un guion inicial, ssh lo tomaría por una opción.
    if not isinstance(destino, str) or destino.startswith("-"):
        raise ConfiguracionInvalida('«destino_ssh» debe ser un texto como "usuario@192.168.1.10", '
                                    "o quedar vacío si piMonitor se ejecuta en la propia Pi.")
    for clave in LISTAS:
        valor = vigilancia[clave]
        if not isinstance(valor, list) or not all(isinstance(x, str) and x for x in valor):
            raise ConfiguracionInvalida(f"«{clave}» debe ser una lista de textos entre comillas.")
    if not vigilancia["discos"]:
        raise ConfiguracionInvalida('«discos» necesita al menos uno, por ejemplo "/".')
    red = datos.get("red", {"abierta": False})
    _comprobar_claves(red, ("abierta",), "[red]")
    if not isinstance(red["abierta"], bool):
        raise ConfiguracionInvalida("«abierta» debe ser true o false, sin comillas.")
    return Configuracion(destino if destino.strip() else None, Politica(
        discos=tuple(vigilancia["discos"]),
        servicios=tuple(vigilancia["servicios"]),
        contenedores=tuple(vigilancia["contenedores"]),
        fallos_conocidos=frozenset(vigilancia["fallos_conocidos"])), red["abierta"])


def _comprobar_claves(tabla, esperadas: tuple[str, ...], donde: str,
                      opcionales: tuple[str, ...] = ()) -> None:
    if not isinstance(tabla, dict):
        raise ConfiguracionInvalida(f"{donde} debe ser una sección.")
    if faltan := [c for c in esperadas if c not in tabla]:
        raise ConfiguracionInvalida(f"Falta en {donde}: {', '.join(faltan)}.")
    # Así una errata no pasa inadvertida.
    if sobran := [c for c in tabla if c not in esperadas + opcionales]:
        raise ConfiguracionInvalida(f"No reconozco en {donde}: {', '.join(sobran)}.")
