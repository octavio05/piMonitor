"""Despliegue con Jenkins: `activar.sh`, la unidad de systemd y la etapa Desplegar del Jenkinsfile.

Se ejecutan los guiones reales en un HOME temporal. En PATH hay programas falsos de systemctl,
loginctl, curl, journalctl, sleep y ssh, que anotan sus órdenes, y un `python3` que cree estar en una Pi.
"""
import configparser
import fcntl
import os
import re
import shlex
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from pimonitor.aplicacion.consultas import ConsultarEstado
from pimonitor.aplicacion.vigilar import Situacion
from pimonitor.configuracion import PUERTO, RAIZ
from pimonitor.interfaz.web import crear_servidor

from .pi_simulada import esperar
from .test_dominio import POLITICA, SANO, medir

URL = f"http://127.0.0.1:{PUERTO}/api/estado"
CONFIGURACION = '''[conexion]
destino_ssh = ""
[vigilancia]
discos = ["/"]
servicios = []
contenedores = ["contenedor-secreto"]
fallos_conocidos = []
'''

# $E es la carpeta donde los programas falsos guardan su estado. El comportamiento de cada
# versión está en $E/comportamiento/<versión>; sin ese archivo, funciona bien.
COMUN = '''E={estado}
comportamiento() {{ cat "$E/comportamiento/$1" 2>/dev/null; }}
en_marcha() {{ cat "$E/servicio" 2>/dev/null; }}
'''
PROGRAMAS = {
    "systemctl": '''
printf 'systemctl %s\\n' "$*" >>"$E/ordenes"
[ "$1" = --user ] || { echo "falta --user" >&2; exit 1; }
[ -n "$XDG_RUNTIME_DIR" ] || exit 1
unidad=$HOME/.config/systemd/user/pimonitor.service
case $2 in
    daemon-reload) cp "$unidad" "$E/unidad-cargada";;
    enable) : >"$E/habilitado";;
    disable) rm -f "$E/habilitado";;
    stop) rm -f "$E/servicio";;
    restart)
        version=$(basename "$(readlink "$HOME/piMonitor/actual")")
        rm -f "$E/servicio" "$E/consultas"
        [ "$(comportamiento "$version")" != restart-falla ] || exit 1
        echo "$version" >"$E/servicio";;
    is-active) [ -f "$E/servicio" ] && [ "$(comportamiento "$(en_marcha)")" != inactivo ];;
    status) exit 3;;
    show) echo MemoryCurrent=1000;;
esac''',
    "loginctl": '''
printf 'loginctl %s\\n' "$*" >>"$E/ordenes"
case $1 in
    show-user) cat "$E/linger";;
    enable-linger) echo yes >"$E/linger";;
esac''',
    "curl": '''
for url; do :; done
[ "$url" = "{url}" ] || { echo "URL inesperada: $url" >&2; exit 3; }
echo x >>"$E/consultas"
n=$(wc -l <"$E/consultas")
conectado=true
case $(comportamiento "$(en_marcha)") in
    sin-panel) exit 7;;
    desconectado) conectado=false;;
    intermitente) [ $((n % 3)) -ne 0 ] || conectado=false;;
    tarda) [ "$n" -gt 4 ] || conectado=false;;
esac
echo "{\\"conectado\\": $conectado, \\"error\\": null}"'''.replace("{url}", URL),
    "journalctl": 'printf "journalctl %s\\n" "$*" >>"$E/ordenes"',
    "sleep": f"exec {shutil.which('sleep')} 0.02",
}
# Ejecuta lo que recibe por la entrada, como `python3 -`, pero con otro archivo de modelo.
PYTHON_EN_LA_PI = '''import sys
from pathlib import Path
from pimonitor.infraestructura import raspberry
raspberry.es_raspberry_pi.__defaults__ = (Path({modelo!r}),)
exec(sys.stdin.read())
'''


class BaseDespliegue(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.carpeta = Path(carpeta.name).resolve()
        self.casa = self.carpeta / "casa"
        self.raiz = self.casa / "piMonitor"
        self.versiones = self.raiz / "versiones"
        self.actual = self.raiz / "actual"
        self.unidad = self.casa / ".config/systemd/user/pimonitor.service"
        self.estado = self.carpeta / "estado"
        for d in (self.versiones, self.estado / "comportamiento", self.carpeta / "bin", self.carpeta / "tmp"):
            d.mkdir(parents=True)
        (self.estado / "linger").write_text("no\n")
        self.modelo = self.carpeta / "modelo"
        self.modelo.write_text("Raspberry Pi 3 Model B Rev 1.2\0")
        for nombre, texto in PROGRAMAS.items():
            self.programa(nombre, texto)
        codigo = PYTHON_EN_LA_PI.format(modelo=str(self.modelo))
        self.programa("python3", f'[ "$*" = - ] || exit 2\n'
                                 f"exec {shlex.quote(sys.executable)} -SB -c {shlex.quote(codigo)}")
        # Entorno mínimo: nada del HOME real, de Jenkins ni de git.
        self.entorno = {"PATH": f"{self.carpeta / 'bin'}{os.pathsep}{os.environ['PATH']}",
                        "HOME": str(self.casa), "TMPDIR": str(self.carpeta / "tmp"), "LC_ALL": "C.UTF-8"}

    def programa(self, nombre, texto):
        ruta = self.carpeta / "bin" / nombre
        ruta.write_text("#!/bin/sh\n" + COMUN.format(estado=shlex.quote(str(self.estado))) + texto + "\n",
                        encoding="utf-8")
        ruta.chmod(0o755)

    def crear(self, nombre, comportamiento=None, configuracion=CONFIGURACION, en=None):
        version = (en or self.versiones) / nombre
        sin_cache = shutil.ignore_patterns("__pycache__")
        shutil.copytree(RAIZ / "pimonitor", version / "pimonitor", ignore=sin_cache)
        shutil.copytree(RAIZ / "despliegue", version / "despliegue", ignore=sin_cache)
        with open(version / "despliegue/pimonitor.service", "a", encoding="utf-8") as f:
            f.write(f"# Unidad de {nombre}\n")
        if configuracion is not None:
            (version / "configuracion.toml").write_text(configuracion, encoding="utf-8")
        if comportamiento:
            self.comportar(nombre, comportamiento)
        return version

    def comportar(self, nombre, comportamiento):
        (self.estado / "comportamiento" / nombre).write_text(comportamiento)

    def orden_activar(self, version):
        return ["sh", str(version / "despliegue/activar.sh")]

    def activar(self, version, espera="0", **entorno):
        """Con espera 0 un servicio que no funciona falla a la primera; uno bueno necesita más."""
        return subprocess.run(self.orden_activar(version), env={**self.entorno, "PIMONITOR_ESPERA": espera, **entorno},
                              cwd=self.casa, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)

    def desplegar(self, nombre, **opciones):
        version = self.crear(nombre, **opciones)
        self.activar_bien(version)
        return version

    def activar_bien(self, version):
        r = self.activar(version, "30")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.comprobar_activa(version.name)
        return r

    def ordenes(self):
        archivo = self.estado / "ordenes"
        return archivo.read_text(encoding="utf-8").splitlines() if archivo.exists() else []

    def olvidar_ordenes(self):
        (self.estado / "ordenes").unlink(missing_ok=True)

    def cambios(self):
        """Las órdenes que cambian el servicio, sin las consultas."""
        acciones = [o.split()[2] for o in self.ordenes() if o.startswith("systemctl --user ")]
        return [a for a in acciones if a not in ("is-active", "status", "show", "reset-failed")]

    def comprobar_activa(self, nombre):
        self.assertEqual(os.readlink(self.actual), f"versiones/{nombre}")
        propia = (self.versiones / nombre / "despliegue/pimonitor.service").read_bytes()
        self.assertEqual(self.unidad.read_bytes(), propia)
        self.assertEqual((self.estado / "unidad-cargada").read_bytes(), propia)
        self.assertEqual((self.estado / "servicio").read_text().strip(), nombre)
        self.assertTrue((self.estado / "habilitado").exists())
        self.assertFalse(os.path.lexists(self.raiz / "actual.nuevo"))

    def comprobar_parado(self):
        self.assertFalse(os.path.lexists(self.actual))
        self.assertFalse(os.path.lexists(self.raiz / "actual.nuevo"))
        self.assertFalse((self.estado / "servicio").exists())
        self.assertFalse((self.estado / "habilitado").exists())

    def nombres(self):
        return {p.name for p in self.versiones.iterdir()}


class PruebasComprobacionesPrevias(BaseDespliegue):
    """Criterio 1: un fallo previo no afecta a la versión en marcha."""

    def comprobar_rechazo(self, version, mensaje, espera="0"):
        self.olvidar_ordenes()
        r = self.activar(version, espera)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("ERROR:", r.stderr)
        self.assertIn(mensaje, r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(self.ordenes(), [])

    def rechazar(self, version, mensaje, **opciones):
        self.comprobar_rechazo(version, mensaje, **opciones)
        self.comprobar_activa("v1")

    def test_configuracion_o_equipo_no_validos(self):
        self.desplegar("v1")
        casos = [("ausente", None, "Falta "),
                 ("toml roto", "esto no es toml", "No puedo leer"),
                 ("incompleta", "[vigilancia]\ndiscos = ['/']\n", "Falta en [vigilancia]"),
                 ("con destino", CONFIGURACION.replace('""', '"alguien@pi.invalid"'), "destino_ssh")]
        for nombre, configuracion, mensaje in casos:
            with self.subTest(nombre):
                self.rechazar(self.crear(nombre, configuracion=configuracion), mensaje)
        v2 = self.crear("v2")
        for nombre, modelo in [("otro equipo", "Orange Pi Zero\0"), ("sin modelo", None)]:
            with self.subTest(nombre):
                if modelo:
                    self.modelo.write_text(modelo)
                else:
                    self.modelo.unlink()
                self.rechazar(v2, "no es una Raspberry Pi")

    def test_sin_version_anterior_tampoco_cambia_nada(self):
        self.comprobar_rechazo(self.crear("v1", configuracion=None), "Falta ")
        self.assertFalse(os.path.lexists(self.actual))
        self.assertFalse(self.unidad.exists())

    def test_otro_despliegue_en_marcha(self):
        self.desplegar("v1")
        v2 = self.crear("v2")
        with open(self.raiz / ".despliegue.lock", "w") as cerrojo:
            fcntl.flock(cerrojo, fcntl.LOCK_EX)
            self.rechazar(v2, "otro despliegue")
        self.activar_bien(v2)  # el cerrojo no queda echado

    def test_ubicacion_incorrecta(self):
        self.desplegar("v1")
        for donde in (self.raiz, self.casa / "otro/versiones", self.raiz / "otras"):
            with self.subTest(donde=donde.name):
                self.rechazar(self.crear("v2", en=donde), "debe estar en")

    def test_espera_no_valida(self):
        self.desplegar("v1")
        v2 = self.crear("v2")
        for espera in ("-1", "1.5", "un rato", "5s"):
            with self.subTest(espera):
                self.rechazar(v2, "PIMONITOR_ESPERA", espera=espera)

    def test_no_sustituye_una_carpeta_datos_dentro_de_la_version(self):
        self.desplegar("v1")
        v2 = self.crear("v2")
        (v2 / "datos").mkdir()
        (v2 / "datos/historico.db").write_text("propio")
        self.rechazar(v2, "no es un enlace")
        self.assertEqual((v2 / "datos/historico.db").read_text(), "propio")

    def test_no_sustituye_actual_si_no_es_un_enlace(self):
        self.actual.mkdir()
        (self.actual / "algo").write_text("mío")
        self.comprobar_rechazo(self.crear("v1"), "no es un enlace")
        self.assertEqual((self.actual / "algo").read_text(), "mío")


class PruebasActivacion(BaseDespliegue):
    """Criterios 2 y 5."""

    def test_primera_version_y_siguiente(self):
        self.desplegar("v1")
        self.assertEqual(self.cambios(), ["daemon-reload", "enable", "restart"])
        self.olvidar_ordenes()
        self.desplegar("v2")
        self.assertEqual(self.cambios(), ["daemon-reload", "enable", "restart"])

    def test_solo_activa_linger_si_no_lo_estaba(self):
        self.desplegar("v1")
        self.assertEqual(sum("enable-linger" in o for o in self.ordenes()), 1)
        self.olvidar_ordenes()
        self.desplegar("v2")
        self.assertTrue(any("show-user" in o for o in self.ordenes()))
        self.assertFalse(any("enable-linger" in o for o in self.ordenes()))

    def test_espera_a_un_servicio_que_tarda(self):
        self.desplegar("v1", comportamiento="tarda")

    def test_vuelve_a_mano_a_una_version_conservada_y_redespliega(self):
        v1, v2, v3 = (self.desplegar(n) for n in ("v1", "v2", "v3"))
        self.activar_bien(v1)
        self.activar_bien(v1)  # la que ya está activa
        self.assertEqual(self.nombres(), {"v1", "v2", "v3"})
        self.activar_bien(v3)
        self.desplegar("v4")
        self.assertEqual(self.nombres(), {"v1", "v3", "v4"})

    def test_acepta_una_ruta_relativa_y_el_enlace_actual(self):
        self.desplegar("v1")
        self.desplegar("v2")
        for ruta, version in [("piMonitor/versiones/v1", "v1"), ("piMonitor/actual", "v1")]:
            with self.subTest(ruta):
                r = self.activar(Path(ruta), "30")
                self.assertEqual(r.returncode, 0, r.stderr)
                self.comprobar_activa(version)


class PruebasVueltaAtras(BaseDespliegue):
    """Criterio 3."""

    FALLOS = ("inactivo", "desconectado", "sin-panel", "restart-falla")

    def test_vuelve_a_la_anterior(self):
        self.desplegar("v1")
        for fallo in self.FALLOS:
            with self.subTest(fallo):
                self.olvidar_ordenes()
                r = self.activar(self.crear(fallo, fallo))
                self.assertNotEqual(r.returncode, 0)
                self.comprobar_activa("v1")
                self.assertEqual(self.cambios(), ["daemon-reload", "enable", "restart"] * 2)
                self.assertIn("Se ha vuelto a la versión v1", r.stderr)
                self.assertTrue(any(o.startswith("journalctl --user") for o in self.ordenes()))
        self.assertEqual(self.nombres(), {"v1", *self.FALLOS})  # un fallo no borra versiones

    def test_sin_version_anterior_queda_parado(self):
        for fallo in self.FALLOS:
            with self.subTest(fallo):
                r = self.activar(self.crear(fallo, fallo))
                self.assertNotEqual(r.returncode, 0)
                self.comprobar_parado()
        self.desplegar("buena")  # y se puede volver a desplegar

    def test_un_servicio_que_se_cae_cada_poco_no_sirve(self):
        self.desplegar("v1")
        r = self.activar(self.crear("v2", "intermitente"), "1")
        self.assertNotEqual(r.returncode, 0)
        self.comprobar_activa("v1")

    def test_avisa_si_tampoco_arranca_la_anterior(self):
        self.desplegar("v1")
        self.comportar("v1", "restart-falla")
        r = self.activar(self.crear("v2", "desconectado"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("tampoco se ha podido volver a v1", r.stderr)
        self.assertNotIn("Se ha vuelto", r.stderr)
        self.assertEqual(os.readlink(self.actual), "versiones/v1")

    def test_si_falla_la_que_ya_estaba_activa_no_dice_que_ha_vuelto(self):
        version = self.desplegar("v1")
        self.comportar("v1", "desconectado")
        r = self.activar(version)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Ya era la versión activa", r.stderr)
        self.assertNotIn("Se ha vuelto", r.stderr)
        self.comprobar_activa("v1")

    def interrumpir(self, version, senal):
        (self.estado / "consultas").unlink(missing_ok=True)
        p = subprocess.Popen(self.orden_activar(version), env={**self.entorno, "PIMONITOR_ESPERA": "60"},
                             cwd=self.casa, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True,
                             # Jenkins usa nohup, y sh no puede capturar una señal que hereda ignorada.
                             # En la Pi lo lanza ssh, que no la ignora.
                             preexec_fn=lambda: signal.signal(signal.SIGHUP, signal.SIG_DFL))
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        en_servicio = self.estado / "servicio"
        esperar(lambda: (self.estado / "consultas").exists() and en_servicio.read_text().strip() == version.name)
        p.send_signal(senal)
        self.assertNotEqual(p.wait(20), 0)

    def test_interrumpido_vuelve_a_la_anterior(self):
        self.desplegar("v1")
        for senal in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(senal.name):
                self.interrumpir(self.crear(senal.name, "desconectado"), senal)
                self.comprobar_activa("v1")

    def test_interrumpido_sin_version_anterior_queda_parado(self):
        self.interrumpir(self.crear("v1", "desconectado"), signal.SIGTERM)
        self.comprobar_parado()


class PruebasConservacion(BaseDespliegue):
    """Criterio 4."""

    def envejecer(self, version, segundos):
        t = version.stat().st_mtime - segundos
        os.utime(version, (t, t))

    def test_conserva_las_tres_mas_recientes(self):
        quedan = []
        for i in range(1, 7):
            version = self.desplegar(f"v{i}")
            quedan.append(version.name)
            self.assertEqual(self.nombres(), set(quedan[-3:]))
            self.envejecer(version, 1000 - i)

    def test_conserva_la_anterior_aunque_sea_la_mas_antigua(self):
        self.envejecer(self.desplegar("v1"), 9000)
        for i in range(4):
            self.envejecer(self.crear(f"fallida{i}"), 100 * i + 100)
        self.desplegar("v2")
        self.assertEqual(self.nombres(), {"v1", "v2", "fallida0", "fallida1"})

    def test_conserva_la_activa_aunque_haya_otras_con_fecha_futura(self):
        self.desplegar("v1")
        for i in range(4):
            self.envejecer(self.crear(f"futura{i}"), -1000 * (i + 1))
        self.desplegar("v2")
        self.assertEqual(self.nombres(), {"v1", "v2", "futura1", "futura2", "futura3"})

    def test_los_datos_se_comparten_y_no_se_borran(self):
        datos = self.raiz / "datos"
        for i in range(1, 7):
            version = self.desplegar(f"v{i}")
            self.assertTrue((version / "datos").samefile(datos))
            (self.actual / "datos" / f"de-v{i}").write_text(f"historial {i}")
        self.assertEqual({p.name: p.read_text() for p in datos.iterdir()},
                         {f"de-v{i}": f"historial {i}" for i in range(1, 7)})
        self.activar(self.crear("mala", "inactivo"))
        self.assertEqual(len(list(datos.iterdir())), 6)

    def test_no_borra_nada_ajeno(self):
        fuera = self.casa / "fuera"
        fuera.mkdir()
        (fuera / "importante").write_text("no tocar")
        (self.raiz / "otra-cosa").write_text("no tocar")
        (self.versiones / "suelto.txt").write_text("no tocar")
        (self.versiones / "enlace").symlink_to(fuera)
        propios = self.crear("con datos propios")
        (propios / "datos").mkdir()
        (propios / "datos/historico.db").write_text("no tocar")
        rara = self.crear("versión rara")
        (rara / "enlace").symlink_to(fuera)
        for p in (self.versiones / "suelto.txt", propios, rara):
            self.envejecer(p, 9000)
        os.utime(self.versiones / "enlace", (1, 1), follow_symlinks=False)
        for i in range(1, 5):
            self.desplegar(f"v{i}")
        self.assertEqual(self.nombres(), {"suelto.txt", "enlace", "con datos propios", "v2", "v3", "v4"})
        for archivo in (fuera / "importante", self.raiz / "otra-cosa", self.versiones / "suelto.txt",
                        propios / "datos/historico.db"):
            self.assertEqual(archivo.read_text(), "no tocar")


class PruebasConElPanelReal(BaseDespliegue):
    """La comprobación de `activar.sh` entiende la respuesta del servidor web de verdad."""

    @unittest.skipUnless(shutil.which("curl"), "necesita curl")
    def test_distingue_conectado_de_desconectado(self):
        vigilar = SimpleNamespace(situacion=Situacion(medir(), SANO))
        sucesos = Mock()
        sucesos.ultimos.return_value = []
        # El puerto se conoce al crear el servidor, y forma parte de la cabecera Host permitida.
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            puerto = s.getsockname()[1]
        servidor = crear_servidor(puerto, ConsultarEstado(vigilar, sucesos, POLITICA, 5), Mock())
        self.addCleanup(servidor.server_close)
        self.addCleanup(servidor.shutdown)
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        # El curl de verdad, con las opciones de activar.sh; solo cambia el puerto.
        self.programa("curl", f'''n=$#
while [ "$n" -gt 0 ]; do
    a=$1; shift; n=$((n - 1))
    [ "$a" != {URL} ] || a=http://127.0.0.1:{puerto}/api/estado
    set -- "$@" "$a"
done
exec {shutil.which("curl")} "$@"''')
        self.desplegar("v1")
        vigilar.situacion = Situacion(medir(), SANO, "La Pi no contesta")
        self.assertNotEqual(self.activar(self.crear("v2")).returncode, 0)
        self.comprobar_activa("v1")


class PruebasUnidad(unittest.TestCase):
    def test_arranca_la_version_actual_con_el_usuario(self):
        unidad = configparser.ConfigParser(interpolation=None)
        unidad.optionxform = str
        unidad.read(RAIZ / "despliegue/pimonitor.service", encoding="utf-8")
        self.assertEqual(unidad["Service"]["WorkingDirectory"], "%h/piMonitor/actual")
        self.assertEqual(unidad["Service"]["ExecStart"], "/usr/bin/python3 -m pimonitor")
        self.assertEqual(unidad["Install"]["WantedBy"], "default.target")


def guion_desplegar():
    """El guion de la etapa Desplegar, tal como lo recibe sh."""
    texto = (RAIZ / "Jenkinsfile").read_text(encoding="utf-8")
    guiones = re.findall(r"sh '''(.*?)'''", texto[texto.index("stage('Desplegar')"):], re.S)
    if len(guiones) != 1:
        raise AssertionError(f"se esperaba un guion en la etapa Desplegar y hay {len(guiones)}")
    guion = guiones[0].replace("\\\n", "")  # Groovy une las líneas acabadas en barra
    if "\\" in guion:
        raise AssertionError("Groovy interpretaría las demás barras invertidas")
    return guion


@unittest.skipUnless(shutil.which("git"), "necesita git")
class PruebasJenkinsfile(BaseDespliegue):
    """Criterio 6: la etapa completa, de git a la versión en marcha."""

    USUARIO, DIRECCION = "usuarioficticio", "pi-ficticia.invalid"

    def setUp(self):
        super().setUp()
        self.jenkins = self.carpeta / "jenkins"
        self.repo = self.carpeta / "repositorio"
        self.jenkins.mkdir()
        sin_cache = shutil.ignore_patterns("__pycache__")
        for d in ("pimonitor", "despliegue"):
            shutil.copytree(RAIZ / d, self.repo / d, ignore=sin_cache)
        shutil.copy(RAIZ / "Jenkinsfile", self.repo)
        self.git("init", "-q")
        self.git("add", "-A")
        self.confirmar("Primera")
        self.clave = self.carpeta / "clave-jenkins"
        self.clave.write_text("clave ficticia")
        self.secreta = self.carpeta / "secreta.toml"
        self.secreta.write_text(CONFIGURACION, encoding="utf-8")
        # Ejecuta la orden en la «Pi»: solo comparte con Jenkins los programas falsos.
        # Con $E/ssh-falla=N, falla la llamada N sin ejecutarla.
        self.programa("ssh", f'''
for orden; do destino=$anterior; anterior=$orden; done
printf '%s\\n' "$orden" >>"$E/ssh"
printf '%s\\n' "$@" >"$E/argumentos-ssh"
[ "$destino" = {self.USUARIO}@{self.DIRECCION} ] || exit 255
[ "$(wc -l <"$E/ssh")" != "$(cat "$E/ssh-falla" 2>/dev/null)" ] || {{ cat >/dev/null; exit 255; }}
cd {shlex.quote(str(self.casa))} && exec env -i PATH="$PATH" HOME="$PWD" LC_ALL=C.UTF-8 sh -c "$orden"''')

    def git(self, *argumentos):
        entorno = {**self.entorno, "HOME": str(self.jenkins), "GIT_CONFIG_NOSYSTEM": "1"}
        for quien in ("AUTHOR", "COMMITTER"):
            entorno |= {f"GIT_{quien}_NAME": "Prueba", f"GIT_{quien}_EMAIL": "prueba@example.invalid"}
        return subprocess.run(["git", *argumentos], cwd=self.repo, env=entorno, check=True,
                              capture_output=True, text=True).stdout.strip()

    def confirmar(self, mensaje):
        self.git("commit", "-q", "--allow-empty", "-m", mensaje)

    def construir(self, numero):
        """Como Jenkins: `sh -xe` en la carpeta de trabajo. Devuelve el resultado y la versión."""
        guion = self.carpeta / "script.sh"
        guion.write_text(guion_desplegar(), encoding="utf-8")
        (self.estado / "ssh").unlink(missing_ok=True)
        entorno = {**self.entorno, "HOME": str(self.jenkins), "JENKINS_HOME": str(self.jenkins),
                   "BUILD_NUMBER": str(numero), "GIT_CONFIG_NOSYSTEM": "1", "PI_CLAVE": str(self.clave),
                   "PI_USUARIO": self.USUARIO, "PI_HOST": self.DIRECCION, "PI_CONFIGURACION": str(self.secreta)}
        r = subprocess.run(["sh", "-xe", str(guion)], cwd=self.repo, env=entorno, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
        self.assertEqual(list((self.carpeta / "tmp").iterdir()), [], "queda el paquete temporal")
        for secreto in (self.USUARIO, self.DIRECCION, str(self.clave), "clave ficticia", "contenedor-secreto"):
            self.assertNotIn(secreto, r.stdout)
        return r, f"{numero}-{self.git('rev-parse', '--short', 'HEAD')}"

    def llamadas_ssh(self):
        archivo = self.estado / "ssh"
        return archivo.read_text(encoding="utf-8").splitlines() if archivo.exists() else []

    def test_despliega_dos_versiones(self):
        (self.repo / "sin-confirmar.txt").write_text("no debe enviarse")
        for numero in (7, 8):
            r, version = self.construir(numero)
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertIn(f"Enviando la versión {version}", r.stdout)
            self.comprobar_activa(version)
            instalada = self.versiones / version
            configuracion = instalada / "configuracion.toml"
            self.assertEqual(stat.S_IMODE(configuracion.stat().st_mode), 0o600)
            self.assertEqual(configuracion.read_bytes(), self.secreta.read_bytes())
            # El código llega entero, y solo lo confirmado.
            paquete = self.carpeta / "esperado.tar"
            self.git("archive", "--format=tar", "-o", str(paquete), "HEAD")
            with tarfile.open(paquete) as t:
                archivos = [m for m in t.getmembers() if m.isfile()]
                self.assertIn("pimonitor/interfaz/panel.html", [m.name for m in archivos])
                for m in archivos:
                    self.assertEqual((instalada / m.name).read_bytes(), t.extractfile(m).read(), m.name)
            self.assertFalse((instalada / "sin-confirmar.txt").exists())
            self.confirmar("Otra")
        self.assertEqual(len(self.nombres()), 2)

    def test_opciones_de_ssh(self):
        self.construir(1)
        argumentos = (self.estado / "argumentos-ssh").read_text(encoding="utf-8").splitlines()
        self.assertEqual(argumentos[:2], ["-i", str(self.clave)])
        for opcion in ("BatchMode=yes", "IdentitiesOnly=yes", "StrictHostKeyChecking=accept-new",
                       f"UserKnownHostsFile={self.jenkins}/.ssh/known_hosts"):
            self.assertIn(opcion, argumentos)
        self.assertEqual(stat.S_IMODE((self.jenkins / ".ssh").stat().st_mode), 0o700)

    def test_si_falla_git_archive_no_envia_nada(self):
        r, version = self.construir(1)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.programa("git", f'[ "$1" != archive ] || exit 128\nexec {shutil.which("git")} "$@"')
        self.assertNotEqual(self.construir(2)[0].returncode, 0)
        self.assertEqual(self.llamadas_ssh(), [])
        self.comprobar_activa(version)

    def test_si_falla_ssh_se_detiene(self):
        r, version = self.construir(1)
        self.assertEqual(r.returncode, 0, r.stdout)
        total = len(self.llamadas_ssh())
        for n in range(1, total + 1):
            with self.subTest(llamada=n):
                (self.estado / "ssh-falla").write_text(str(n))
                self.olvidar_ordenes()
                r, _ = self.construir(1 + n)
                self.assertNotEqual(r.returncode, 0)
                self.assertEqual(len(self.llamadas_ssh()), n)
                self.assertEqual(self.ordenes(), [])
                self.comprobar_activa(version)

    def test_al_cancelar_no_deja_el_paquete(self):
        """`construir` comprueba que no queda. Solo dash, el `sh` de Jenkins, lo dejaría sin capturar la señal."""
        self.programa("ssh", 'echo x >>"$E/ssh"; kill -TERM $PPID; exit 0')
        self.assertNotEqual(self.construir(1)[0].returncode, 0)
        self.assertEqual(len(self.llamadas_ssh()), 1)

    def test_si_no_arranca_en_la_pi_falla_y_vuelve_atras(self):
        _, version = self.construir(1)
        self.confirmar("Rota")
        self.comportar(f"2-{self.git('rev-parse', '--short', 'HEAD')}", "restart-falla")
        r, _ = self.construir(2)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no funciona", r.stdout)
        self.comprobar_activa(version)

    def test_no_reutiliza_la_carpeta_de_una_version_que_ya_existe(self):
        _, version = self.construir(1)
        self.assertNotEqual(self.construir(1)[0].returncode, 0)
        self.assertEqual(len(self.llamadas_ssh()), 1)
        self.comprobar_activa(version)


if __name__ == "__main__":
    unittest.main()
