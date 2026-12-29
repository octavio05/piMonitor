"""Adaptadores de persistencia. Cada operación abre su conexión, así que
pueden usarse desde el hilo que vigila y desde los del servidor web."""
import sqlite3
from contextlib import closing
from pathlib import Path

from ..aplicacion.consultas import Historico
from ..dominio.medicion import Medicion
from ..dominio.politica import Nivel
from ..dominio.vigilancia import Suceso

COLUMNAS = ("temp", "carga", "cpu", "espera", "ram", "swap", "baja", "sube")


class BaseSQLite:
    def __init__(self, ruta: Path):
        self._ruta = ruta
        ruta.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.abrir()) as b, b:
            b.execute("PRAGMA journal_mode=WAL")
            b.execute("CREATE TABLE IF NOT EXISTS muestras (t INTEGER PRIMARY KEY, uptime REAL, "
                      + ", ".join(f"{c} REAL" for c in COLUMNAS) + ")")
            b.execute("CREATE TABLE IF NOT EXISTS eventos (t INTEGER, nivel TEXT, texto TEXT)")

    def abrir(self) -> sqlite3.Connection:
        b = sqlite3.connect(self._ruta, timeout=10)
        b.execute("PRAGMA synchronous=NORMAL")
        return b


class MedicionesSQLite:
    """Repositorio de mediciones y lector del histórico."""

    def __init__(self, base: BaseSQLite):
        self._base = base

    def guardar(self, m: Medicion) -> None:
        fila = (int(m.momento), m.lectura.encendida, m.lectura.temperatura, m.lectura.carga[0],
                m.cpu, m.espera, m.ram_en_uso, m.swap_en_uso, m.bajada, m.subida)
        with closing(self._base.abrir()) as b, b:
            b.execute(f"INSERT OR REPLACE INTO muestras VALUES ({','.join('?' * len(fila))})", fila)

    def ultimo_arranque(self) -> float | None:
        with closing(self._base.abrir()) as b:
            fila = b.execute("SELECT t - uptime FROM muestras ORDER BY t DESC LIMIT 1").fetchone()
        return fila[0] if fila else None

    def borrar_anteriores(self, momento: float) -> None:
        with closing(self._base.abrir()) as b, b:
            b.execute("DELETE FROM muestras WHERE t < ?", (momento,))

    def resumir(self, desde: int, hasta: int, tramo: int) -> Historico:
        # En temperatura y carga interesan los picos; en el resto, la media.
        campos = ", ".join(f"round({'max' if c in ('temp', 'carga') else 'avg'}({c}), 2)" for c in COLUMNAS)
        with closing(self._base.abrir()) as b:
            filas = b.execute(f"SELECT t/?*?, {campos} FROM muestras WHERE t BETWEEN ? AND ? "
                              "GROUP BY t/? ORDER BY 1", (tramo, tramo, desde, hasta, tramo)).fetchall()
        return Historico(desde, hasta, tramo, ("t", *COLUMNAS), filas)


class SucesosSQLite:
    def __init__(self, base: BaseSQLite):
        self._base = base

    def guardar(self, s: Suceso) -> None:
        with closing(self._base.abrir()) as b, b:
            b.execute("INSERT INTO eventos VALUES (?,?,?)", (int(s.momento), s.nivel.value, s.texto))

    def ultimos(self, cuantos: int) -> list[Suceso]:
        with closing(self._base.abrir()) as b:
            filas = b.execute("SELECT t, nivel, texto FROM eventos ORDER BY rowid DESC LIMIT ?", (cuantos,)).fetchall()
        return [Suceso(t, Nivel(n), x) for t, n, x in filas]

    def borrar_anteriores(self, momento: float) -> None:
        with closing(self._base.abrir()) as b, b:
            b.execute("DELETE FROM eventos WHERE t < ?", (momento,))
