"""Adaptador del puerto RaspberryPi: una única conexión SSH permanente.

En la Pi solo queda un `sh` esperando órdenes, que termina solo cuando se
cierra la conexión. No se instala ni se modifica nada.
"""
import json
import os
import select
import shlex
import subprocess
import time

from ..dominio.inventario import Contenedor, Disco, Inventario, Servicio
from ..dominio.medicion import Lectura
from ..dominio.puertos import PiInaccesible

# F: lectura rápida (/proc, /sys y vcgencmd). L: lectura lenta.
GUION = r"""
while read -r orden; do
  case $orden in
  F)
    read -r v </sys/class/thermal/thermal_zone0/temp; echo "temp $v"
    read -r v </proc/loadavg; echo "carga $v"
    read -r v </proc/uptime; echo "uptime $v"
    read -r v </proc/stat; echo "stat $v"
    while read -r k v _; do
      case $k in MemTotal:|MemAvailable:|SwapTotal:|SwapFree:) echo "$k $v";; esac
    done </proc/meminfo
    while read -r k v; do case $k in eth0:) echo "red $v";; esac; done </proc/net/dev
    # Swap comprimida (zram): lo que ocupa en RAM y lo trasladado a la tarjeta SD.
    z=/sys/block/zram0
    [ -r $z/mm_stat ] && read -r v <$z/mm_stat && echo "zram_ram $v"
    [ -r $z/bd_stat ] && read -r v <$z/bd_stat && echo "zram_sd $v"
    echo "energia $(timeout 3 vcgencmd get_throttled)"
    ;;
  L)
    timeout 5 df -kP @DISCOS@ | while read -r l; do echo "df $l"; done
    for s in @SERVICIOS@; do echo "servicio $s $(systemctl is-active $s)"; done
    systemctl --failed --no-legend --plain | while read -r u _; do echo "fallo $u"; done
    echo "docker $(curl -s --max-time 8 --unix-socket /var/run/docker.sock 'http://localhost/containers/json?all=1')"
    ;;
  esac
  echo FIN
done
"""


def interpretar_lectura(lineas: list[str]) -> Lectura:
    v = {}
    for linea in lineas:
        clave, _, resto = linea.partition(" ")
        v[clave] = resto.split()
    # /proc/stat: cpu user nice system idle iowait irq softirq steal
    cpu = [int(x) for x in v["stat"][1:9]]
    red = v.get("red")
    energia = "".join(v.get("energia", []))
    # mm_stat: el tercer campo son bytes. bd_stat: el primero son páginas de 4 KiB.
    zram_ram, zram_sd = v.get("zram_ram"), v.get("zram_sd")
    swap_en_ram = swap_en_sd = None
    if zram_ram:
        swap_en_ram = int(zram_ram[2]) / 1048576
        swap_en_sd = int(zram_sd[0]) * 4 / 1024 if zram_sd else 0.0
    return Lectura(
        temperatura=int(v["temp"][0]) / 1000,
        carga=tuple(float(x) for x in v["carga"][:3]),
        encendida=float(v["uptime"][0]),
        cpu_total=sum(cpu), cpu_inactiva=cpu[3], cpu_espera=cpu[4],
        ram_total=int(v["MemTotal:"][0]) / 1024, ram_disponible=int(v["MemAvailable:"][0]) / 1024,
        swap_total=int(v["SwapTotal:"][0]) / 1024, swap_libre=int(v["SwapFree:"][0]) / 1024,
        bytes_recibidos=int(red[0]) if red else None,
        bytes_enviados=int(red[8]) if red else None,
        energia=int(energia.split("=")[1], 16) if "=0x" in energia else None,
        swap_en_ram=swap_en_ram, swap_en_sd=swap_en_sd)


def interpretar_inventario(lineas: list[str]) -> Inventario:
    discos, servicios, fallos, contenedores = [], [], [], None
    for linea in lineas:
        clave, _, v = linea.partition(" ")
        if clave == "df":
            c = v.split(None, 5)
            if len(c) == 6 and c[1].isdigit():  # descarta la cabecera
                discos.append(Disco(c[5], int(c[1]) / 1048576, int(c[3]) / 1048576, int(c[4].rstrip("%"))))
        elif clave == "servicio":
            nombre, _, estado = v.partition(" ")
            servicios.append(Servicio(nombre, estado or "desconocido"))
        elif clave == "fallo":
            fallos.append(v)
        elif clave == "docker":
            try:
                contenedores = tuple(Contenedor(c["Names"][0].lstrip("/"), c["State"], c["Status"])
                                     for c in json.loads(v))
            except (ValueError, KeyError, IndexError, TypeError):
                contenedores = None
    return Inventario(tuple(discos), tuple(servicios), tuple(fallos), contenedores)


class RaspberryPorSSH:
    def __init__(self, destino: str, discos: tuple[str, ...], servicios: tuple[str, ...]):
        guion = (GUION.replace("@DISCOS@", shlex.join(discos)).replace("@SERVICIOS@", shlex.join(servicios)))
        self._orden = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8",
                       "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=3",
                       destino, "exec sh -c " + shlex.quote(guion)]
        self._proceso = None
        self._resto = b""

    def leer(self) -> Lectura:
        return self._pedir("F", 20, interpretar_lectura)

    def inventariar(self) -> Inventario:
        return self._pedir("L", 30, interpretar_inventario)

    def desconectar(self) -> None:
        p, self._proceso, self._resto = self._proceso, None, b""
        if p is None:
            return
        p.kill()
        p.wait()
        for f in (p.stdin, p.stdout, p.stderr):
            try:
                f.close()
            except OSError:
                pass

    def _pedir(self, orden, espera, interpretar):
        try:
            return interpretar(self._intercambiar(orden, espera))
        except OSError as e:
            raise PiInaccesible(str(e)) from e
        except (KeyError, ValueError, IndexError) as e:
            raise PiInaccesible("respuesta incompleta") from e

    def _intercambiar(self, orden: str, espera: float) -> list[str]:
        if self._proceso is None:
            # Sesión propia: así Ctrl+C no corta SSH antes de tiempo.
            self._proceso = subprocess.Popen(self._orden, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                             stderr=subprocess.PIPE, start_new_session=True)
        p = self._proceso
        p.stdin.write(orden.encode() + b"\n")
        p.stdin.flush()
        limite = time.monotonic() + espera
        while b"\nFIN\n" not in b"\n" + self._resto:
            queda = limite - time.monotonic()
            if queda <= 0 or not select.select([p.stdout], [], [], queda)[0]:
                raise TimeoutError("la Pi no responde a tiempo")
            trozo = os.read(p.stdout.fileno(), 65536)
            if not trozo:
                error = p.stderr.read().decode(errors="replace").strip()
                raise ConnectionError(error.splitlines()[-1] if error else "conexión cerrada")
            self._resto += trozo
        texto, _, self._resto = (b"\n" + self._resto).partition(b"\nFIN\n")
        return texto.decode(errors="replace").strip().splitlines()
