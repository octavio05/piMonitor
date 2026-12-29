"""Una Raspberry Pi de mentira: archivos de /proc y /sys y programas en una carpeta temporal.

El guion que se ejecuta es el real, con el `sh` de este equipo; solo cambian las rutas.
"""
import os
import time
from pathlib import Path

ARCHIVOS = {
    "proc/device-tree/model": "Raspberry Pi 3 Model B Rev 1.2\0",
    "proc/loadavg": "0.50 0.40 0.30 1/200 999\n",
    "proc/uptime": "1000.50 3000.00\n",
    "proc/stat": "cpu  10 20 30 400 50 6 7 8 0 0\ncpu0 1 1 1 1 1 1 1 1 0 0\n",
    "proc/meminfo": "MemTotal:  925696 kB\nMemFree: 1 kB\nMemAvailable:  307200 kB\n"
                    "SwapTotal:  924672 kB\nSwapFree:  238592 kB\n",
    "proc/net/dev": "Inter-| Receive | Transmit\n    lo: 9 9 9 9 9 9 9 9 9 9\n"
                    "  eth0: 1000 1 0 0 0 0 0 0 2000 1 0 0 0 0 0 0\n",
    "sys/class/thermal/thermal_zone0/temp": "61500\n",
}
PROGRAMAS = {
    "vcgencmd": "echo throttled=0x50000",
    "df": 'echo "Filesystem 1024-blocks Used Available Capacity Mounted on"\n'
          'echo "/dev/root 30408704 19922944 10485760 67% /"\n'
          'echo "/dev/sda1 1048576 524288 524288 50% /mi disco"',
    "systemctl": 'case $1 in is-active) echo active;; *) echo "viejo.service loaded failed failed Viejo";; esac',
    "curl": """echo '[{"Names":["/bot"],"State":"running","Status":"Up 2 days"}]'""",
    "notify-send": ":",
}


class PiSimulada:
    def __init__(self, carpeta):
        self.carpeta = Path(carpeta)
        for ruta, texto in ARCHIVOS.items():
            self.escribir(ruta, texto)
        for nombre, texto in PROGRAMAS.items():
            self.programa(nombre, texto)
        self.path = f"{self.carpeta / 'bin'}{os.pathsep}{os.environ['PATH']}"

    def escribir(self, ruta, texto):
        destino = self.carpeta / ruta
        destino.parent.mkdir(parents=True, exist_ok=True)
        # Se sustituye entero: el guion puede estar leyéndolo.
        provisional = destino.with_name(destino.name + ".nuevo")
        provisional.write_text(texto, encoding="utf-8")
        provisional.replace(destino)

    def programa(self, nombre, texto):
        self.escribir(f"bin/{nombre}", "#!/bin/sh\n" + texto + "\n")
        (self.carpeta / "bin" / nombre).chmod(0o755)

    def atascar(self, nombre):
        """El programa no termina. Devuelve una función que espera a que se ejecute y da su PID."""
        aviso = self.carpeta / f"{nombre}.pid"
        self.programa(nombre, f'echo $$ >"{aviso}.nuevo"; mv "{aviso}.nuevo" "{aviso}"; exec sleep 120')
        return lambda: int(esperar(lambda: aviso.exists() and aviso.read_text()))

    def adaptar(self, codigo):
        """Cambia las rutas del sistema por las de la carpeta."""
        return codigo.replace("/proc/", f"{self.carpeta}/proc/").replace("/sys/", f"{self.carpeta}/sys/")

    def procesos(self):
        """Los procesos vivos cuya orden menciona la carpeta: el guion y lo que haya lanzado."""
        pids = []
        for p in Path("/proc").glob("[0-9]*"):
            try:
                if os.fsencode(self.carpeta) in (p / "cmdline").read_bytes():
                    pids.append(int(p.name))
            except OSError:
                pass  # ha terminado mientras tanto
        return pids


def vive(pid):
    try:
        estado = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0]
    except OSError:
        return False
    return estado not in "ZX"  # terminado, aunque nadie lo haya recogido todavía


def esperar(condicion, segundos=30):
    """Repite `condicion` hasta que devuelva algo verdadero, y lo devuelve.

    El margen es amplio porque las pruebas también se ejecutan en la Pi, a veces muy cargada.
    """
    limite = time.monotonic() + segundos
    while not (valor := condicion()):
        if time.monotonic() > limite:
            raise AssertionError("no se ha cumplido la condición a tiempo")
        time.sleep(0.02)
    return valor
