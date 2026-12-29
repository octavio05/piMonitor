"""Adaptadores de persistencia. Cada operación abre su conexión, así que
pueden usarse desde el hilo que vigila y desde los del servidor web."""
import sqlite3
import threading
import time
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
    """Repositorio de mediciones y lector del histórico.

    Agrupa las escrituras cada `cada_escritura` segundos (0 = inmediatas) para
    no desgastar una tarjeta SD. Quien lo crea debe llamar a `volcar` al cerrar.
    """

    def __init__(self, base: BaseSQLite, cada_escritura: float = 0):
        self._base, self._cada_escritura = base, cada_escritura
        self._cerrojo = threading.Lock()  # protege lo pendiente
        self._pendientes = []
        self._ultimo_volcado = time.monotonic()

    def guardar(self, m: Medicion) -> None:
        fila = (int(m.momento), m.lectura.encendida, m.lectura.temperatura, m.lectura.carga[0],
                m.cpu, m.espera, m.ram_en_uso, m.swap_en_uso, m.bajada, m.subida)
        with self._cerrojo:
            self._pendientes.append(fila)
            toca = time.monotonic() - self._ultimo_volcado >= self._cada_escritura
        if toca:
            self.volcar()

    def volcar(self) -> None:
        """Escribe lo pendiente. Si falla, lo conserva para el siguiente intento."""
        with self._cerrojo:
            if self._pendientes:
                huecos = ",".join("?" * len(self._pendientes[0]))
                with closing(self._base.abrir()) as b, b:
                    b.executemany(f"INSERT OR REPLACE INTO muestras VALUES ({huecos})", self._pendientes)
                self._pendientes.clear()
            self._ultimo_volcado = time.monotonic()

    def ultimo_arranque(self) -> float | None:
        self.volcar()
        with closing(self._base.abrir()) as b:
            fila = b.execute("SELECT t - uptime FROM muestras ORDER BY t DESC LIMIT 1").fetchone()
        return fila[0] if fila else None

    def borrar_anteriores(self, momento: float) -> None:
        self.volcar()
        with closing(self._base.abrir()) as b, b:
            b.execute("DELETE FROM muestras WHERE t < ?", (momento,))

    def resumir(self, desde: int, hasta: int, tramo: int) -> Historico:
        self.volcar()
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
