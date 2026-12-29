#!/bin/sh
# Activa en la Raspberry Pi la versión que contiene este archivo:
#   ~/piMonitor/versiones/<versión>/despliegue/activar.sh
# Si no arranca bien, vuelve a la anterior. Lo ejecuta Jenkins (ver Jenkinsfile).
#
# PIMONITOR_ESPERA: segundos, como máximo, para que el servicio funcione (60 si no se indica).
set -eu

SERVICIO=pimonitor
URL=http://127.0.0.1:8765/api/estado
ESPERA=${PIMONITOR_ESPERA:-60}
CONSERVAR=3

VERSION=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd -P)
VERSIONES=$(dirname -- "$VERSION")
RAIZ=$(dirname -- "$VERSIONES")
ACTUAL=$RAIZ/actual
UNIDADES=$HOME/.config/systemd/user

# Sin sesión gráfica puede faltar, y systemctl --user la necesita.
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"

fallar() {
    echo "ERROR: $*" >&2
    exit 1
}

# Cambia «actual» en un solo paso, sin que deje de existir.
apuntar_a() {
    rm -f -- "$ACTUAL.nuevo"
    ln -s -- "versiones/$(basename -- "$1")" "$ACTUAL.nuevo"
    mv -T -- "$ACTUAL.nuevo" "$ACTUAL"
}

arrancar() {
    mkdir -p -- "$UNIDADES"
    cp -- "$1/despliegue/$SERVICIO.service" "$UNIDADES/$SERVICIO.service"
    systemctl --user daemon-reload
    systemctl --user enable "$SERVICIO"
    # Olvida los fallos anteriores, que podrían agotar el límite de reintentos.
    systemctl --user reset-failed "$SERVICIO" 2>/dev/null || true
    systemctl --user restart "$SERVICIO"
}

funciona() {
    systemctl --user is-active --quiet "$SERVICIO" || return 1
    estado=$(curl -fs --noproxy '*' --max-time 5 "$URL") || return 1
    printf '%s\n' "$estado" | grep -Eq '"conectado": *true'
}

# Exige tres comprobaciones seguidas: un servicio que se cae al poco de arrancar pasaría una sola.
esperar_a_que_funcione() {
    limite=$(($(date +%s) + ESPERA))
    seguidas=0
    while :; do
        if funciona; then seguidas=$((seguidas + 1)); else seguidas=0; fi
        [ "$seguidas" -lt 3 ] || return 0
        [ "$(date +%s)" -lt "$limite" ] || return 1
        sleep 2
    done
}

revertir() {
    echo "La versión $(basename -- "$VERSION") no funciona. Estado y registro:" >&2
    systemctl --user status "$SERVICIO" --no-pager >&2
    journalctl --user -u "$SERVICIO" -n 40 --no-pager >&2
    if [ -n "$anterior" ]; then
        # Fuera del «if»: dentro, sh no aplicaría set -e.
        (set -e; apuntar_a "$anterior"; arrancar "$anterior")
        if [ $? -ne 0 ]; then
            echo "ERROR: tampoco se ha podido volver a $(basename -- "$anterior")." >&2
        elif [ "$anterior" = "$VERSION" ]; then
            echo "Ya era la versión activa: se ha reiniciado, pero no hay otra a la que volver." >&2
        else
            echo "Se ha vuelto a la versión $(basename -- "$anterior")." >&2
        fi
    else
        systemctl --user stop "$SERVICIO"
        systemctl --user disable "$SERVICIO"
        rm -f -- "$ACTUAL" "$ACTUAL.nuevo"
        echo "No había versión anterior: el servicio queda parado." >&2
    fi
}

al_salir() {
    codigo=$?
    trap - EXIT
    trap '' HUP INT TERM PIPE
    set +e
    if [ -n "$cambiando" ]; then
        revertir
        [ "$codigo" -ne 0 ] || codigo=1
    fi
    exit "$codigo"
}

borrar_antiguas() {
    ls -1t -- "$VERSIONES" | tail -n "+$((CONSERVAR + 1))" | while IFS= read -r nombre; do
        vieja=$VERSIONES/$nombre
        if [ -L "$vieja" ] || [ ! -d "$vieja" ] ||
           [ "$vieja" = "$VERSION" ] || [ "$vieja" = "$anterior" ]; then
            continue
        fi
        # Se quita el enlace, nunca los datos.
        if [ -L "$vieja/datos" ]; then rm -- "$vieja/datos"; fi
        if [ -e "$vieja/datos" ]; then
            echo "Aviso: no se borra $nombre porque contiene datos propios." >&2
            continue
        fi
        rm -rf -- "$vieja"
        echo "Borrada la versión antigua $nombre."
    done
}

# --- Comprobaciones: hasta el cambio, un fallo no afecta a la versión en marcha ---

case $ESPERA in
    ''|*[!0-9]*) fallar "PIMONITOR_ESPERA debe ser un número entero de segundos." ;;
esac
# pimonitor.service usa esa carpeta fija.
[ "$(basename -- "$VERSIONES")" = versiones ] && [ "$RAIZ" -ef "$HOME/piMonitor" ] ||
    fallar "este archivo debe estar en ~/piMonitor/versiones/<versión>/despliegue/."

exec 9>"$RAIZ/.despliegue.lock"
flock -n 9 || fallar "ya hay otro despliegue en marcha."

cd -- "$VERSION"
python3 - <<'FIN' || fallar "la versión no se puede activar; no se ha cambiado nada."
from pimonitor.configuracion import ConfiguracionInvalida, cargar
from pimonitor.infraestructura.raspberry import es_raspberry_pi

try:
    configuracion = cargar()
except ConfiguracionInvalida as e:
    raise SystemExit(str(e))
if configuracion.destino_ssh is not None:
    raise SystemExit('En la Pi, «destino_ssh» debe quedar vacío: destino_ssh = ""')
if not es_raspberry_pi():
    raise SystemExit("Este equipo no es una Raspberry Pi.")
FIN

if [ -e "$ACTUAL" ] && [ ! -L "$ACTUAL" ]; then
    fallar "$ACTUAL no es un enlace."
fi
if [ -e "$VERSION/datos" ] && [ ! -L "$VERSION/datos" ]; then
    fallar "$VERSION/datos no es un enlace."
fi
mkdir -p -- "$RAIZ/datos"
ln -sfn -- ../../datos "$VERSION/datos"

# Para que el servicio arranque con la Pi y siga sin sesiones abiertas.
usuario=$(id -un)
if [ "$(loginctl show-user "$usuario" -p Linger --value 2>/dev/null)" != yes ]; then
    loginctl enable-linger "$usuario"
fi

anterior=
if [ -d "$ACTUAL" ]; then anterior=$(readlink -f -- "$ACTUAL"); fi

# --- Cambio: desde aquí, cualquier fallo o interrupción vuelve atrás ---

cambiando=
trap al_salir EXIT
trap 'exit 1' HUP INT TERM PIPE
cambiando=1

apuntar_a "$VERSION"
arrancar "$VERSION"
esperar_a_que_funcione || fallar "el servicio no funciona tras $ESPERA s."

cambiando=
echo "piMonitor funciona con la versión $(basename -- "$VERSION"). Memoria, en bytes:"
systemctl --user show -p MemoryCurrent,MemoryPeak "$SERVICIO" || true
borrar_antiguas || echo "Aviso: no se han podido borrar todas las versiones antiguas." >&2
