# AGENTS.md

Instrucciones para los agentes de IA que trabajen en este repositorio.

piMonitor es un panel web local, de solo lectura, que vigila la Raspberry Pi de casa. Tiene dos modos, según `destino_ssh`: **SSH** (se ejecuta en el PC) y **nativo** (vacío: se ejecuta en la propia Pi y solo arranca si el equipo es una Raspberry Pi). Código, interfaz y documentación están en español.

## Stack

Sin dependencias externas, compilación ni linter.

- **Backend:** Python 3.11 o posterior, por `tomllib` (desarrollado con 3.15), solo biblioteca estándar: `http.server` para la web, `threading` para la vigilancia y `unittest` para las pruebas.
- **Datos:** SQLite en modo WAL, mediante `sqlite3`.
- **Frontend:** un único `panel.html` con HTML, CSS y JavaScript sin framework; gráficas SVG propias y actualización por `fetch` cada 5 s.
- **Programas del PC (modo SSH):** `ssh` (con clave ya autorizada) y `notify-send` para los avisos de escritorio.
- **En la Pi:** `sh`, `vcgencmd`, `df`, `systemctl`, `timeout` y `curl` (socket de Docker), ya presentes en el sistema. El modo nativo necesita además Python.

## Comandos

```bash
python3 -m pimonitor      # panel en http://127.0.0.1:8765; con destino_ssh, se conecta a la Pi real
python3 -m unittest       # todas las pruebas (no necesitan la Pi)
python3 -m unittest tests.test_dominio.PruebasVigilancia.test_detecta_reinicio   # una sola
```

`panel.html` se lee en cada petición: basta recargar el navegador. Los cambios en Python exigen reiniciar el programa. Si el puerto 8765 está ocupado, probablemente ya hay una instancia del usuario en marcha.

## Arquitectura (DDD)

Las dependencias apuntan hacia `dominio/`, que no debe importar SSH, SQLite, HTTP ni otras capas. `__main__.py` es la raíz de composición y elige el modo; `configuracion.py` contiene los intervalos y `cargar()`, que lee `configuracion.toml` (destino SSH y acceso desde la red, opcionales, y elementos vigilados) y crea la `Politica`. Los umbrales son los valores por defecto de `Politica`.

Recorrido de una ronda, coordinado por `aplicacion/vigilar.py`:

1. El puerto `RaspberryPi` devuelve una `Lectura` (contadores acumulados) cada 5 s y un `Inventario` (discos, servicios, contenedores) cada 30 s.
2. `Medicion.desde(lectura, anterior, momento)` calcula porcentajes y velocidades. Usa el tiempo encendido de la Pi, no el reloj del PC, para que una suspensión del PC no falsee los datos.
3. `Politica` decide qué es un problema. El agregado `Vigilancia` abre o cierra avisos solo tras varias lecturas seguidas (el valor de cada `Origen`) y devuelve `Suceso`s, que se guardan y se notifican.
4. El resultado se publica en `VigilarPi.situacion`, una foto inmutable que se sustituye entera: así la leen sin cerrojos los hilos del servidor web.

Los dos modos comparten `infraestructura/raspberry.py`: `RaspberryPorSSH` y `RaspberryNativa` solo aportan la orden que lanza el mismo `GUION`. En modo nativo, `MedicionesSQLite` agrupa las escrituras cada 60 s (`CADA_ESCRITURA_NATIVO`) para no desgastar la SD; toda consulta de mediciones, la limpieza y el cierre vuelcan antes lo pendiente.

Las consultas del panel (`aplicacion/consultas.py`) no pasan por el agregado. Los nombres del JSON de `ConsultarEstado` y las columnas de `infraestructura/sqlite.py` los usa directamente `interfaz/panel.html`: hay que cambiarlos a la vez.

Los textos de estado de energía que muestran la tarjeta «Temperatura» y su leyenda, y sus condiciones, se definen solo en `dominio/energia.py` (`EstadoEnergia`, en orden de prioridad). No los repitas en `panel.html`.

## Despliegue

El `Jenkinsfile` pasa las pruebas y envía la versión a `~/piMonitor/versiones/` en la Pi, donde `despliegue/activar.sh` la activa como servicio de usuario (`despliegue/pimonitor.service`) y vuelve a la anterior si no funciona. `activar.sh` y la etapa Desplegar deben funcionar en `sh` POSIX (dash). La dirección, la clave y la configuración de la Pi están en credenciales de Jenkins, nunca en git. `activar.sh` depende del campo `conectado` de `/api/estado`: si lo cambias, cámbialo también ahí. `tests/test_despliegue.py` lo prueba todo sin la Pi.

## Restricciones

- **Solo lectura en la Pi.** Es una Pi 3 con 904 MB de RAM que aloja bots importantes. No instales, copies ni modifiques nada en ella por tu cuenta. El modo nativo lo despliega el usuario, a mano o lanzando el trabajo de Jenkins (no lo lances tú sin que lo pida); aun así, piMonitor solo lee el sistema y escribe únicamente en su propia carpeta `datos/`.
- **Consultas ligeras.** Se mantiene un único `sh` permanente, a través de una sola conexión SSH o en la propia Pi (`GUION` en `raspberry.py`), que recibe órdenes `F` (rápida) y `L` (lenta) y responde hasta la línea `FIN`. La rápida se limita a `/proc`, `/sys` y `vcgencmd`; lo más costoso va en la lenta. Docker se consulta por su socket porque `docker ps` tardó 1,9 s.
- **Límites de tiempo.** El adaptador espera 20 s la rápida y 30 s la lenta. En `GUION`, cada programa tiene su límite (3 s `vcgencmd` y cada `systemctl`, 5 s `df`, 8 s `curl`): la suma de la lenta, 16 s más 3 por servicio, debe caber en los 30 s. Usa `timeout --foreground`: así `cerrar()` alcanza al matar el grupo de procesos todo lo que esté en marcha.
- **Errores de conexión.** El adaptador de la Pi los convierte en `PiInaccesible`, que provoca desconexión y reintento. Cualquier otra excepción cierra el programa a propósito, para no mostrar datos viejos como actuales.
- **Web local, con red optativa.** Por defecto escucha en `127.0.0.1`; en modo nativo se ve desde otro equipo con un túnel SSH que use el 8765 también como puerto local. Con `abierta = true` en `[red]` escucha en `0.0.0.0`, para que sigan valiendo el túnel y la comprobación de `activar.sh`. No tiene autenticación por decisión del usuario: por eso el panel debe seguir siendo de solo lectura. No quites el rechazo de clientes con IP pública ni la comprobación de la cabecera `Host`, que evita que una web ajena lea el panel (DNS rebinding): con la red abierta solo admite, con el puerto exacto, IPv4 literales, `localhost` y el nombre del equipo, solo o con `.local`.
- **Datos personales fuera de git.** `configuracion.toml` está en `.gitignore`; no copies sus valores al código, las pruebas ni la documentación. Si añades una clave, actualiza también `configuracion.ejemplo.toml`.
- `datos/` contiene el histórico real del usuario. Para probar, usa una base temporal.

## Flujo de trabajo con IA

- Las funcionalidades nuevas siguen la skill `nueva-funcionalidad`: requisitos, plan aprobado por el usuario, implementación, pruebas y documentación.
- `docs/features/` guarda, cuando existe, qué se hizo en cada funcionalidad y por qué. Consúltala antes de cambiar una.
- Las skills reales están en `.agents/skills/`; en `.claude/skills/` solo hay un enlace a cada una. Los subagentes están en `.claude/agents/`, con el formato de Claude Code.
