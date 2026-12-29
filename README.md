# piMonitor

Panel local, de solo lectura, para vigilar la Raspberry Pi. Solo usa la biblioteca
estándar de Python (3.11 o posterior). Tiene dos modos:

| | Modo SSH | Modo nativo |
|---|---|---|
| Dónde se ejecuta | En tu PC | En la propia Raspberry Pi |
| `destino_ssh` en `configuracion.toml` | `"usuario@IP-de-la-pi"` | Vacío o sin poner |
| Qué se copia en la Pi | Nada | La carpeta del proyecto |
| Avisos | En el escritorio y en el panel | En el panel; en el escritorio, solo si la Pi tiene |
| Histórico en disco | Cada muestra, al momento | Cada 60 s, para no desgastar la tarjeta SD; más a menudo con el panel abierto en rangos cortos |

El modo se elige solo, según `destino_ssh`, y se indica en la terminal al arrancar.

## Modo SSH: desde tu PC

1. Comprueba que entras en la Pi sin escribir contraseñas:

       ssh -o BatchMode=yes usuario@192.168.1.10 echo funciona

   Si falla, crea una clave **en el PC**, no en la Pi, y autorízala:

       ssh-keygen -t ed25519
       ssh-copy-id usuario@192.168.1.10

   Si le pones una frase de paso, cárgala con `ssh-add` antes de arrancar.

2. En la carpeta del proyecto, crea la configuración (solo la primera vez):

       cp configuracion.ejemplo.toml configuracion.toml

   Pon el usuario y la IP de tu Pi en `destino_ssh`, y lo que quieras vigilar en
   `[vigilancia]`.

3. Arranca y abre <http://127.0.0.1:8765>:

       python3 -m pimonitor

## Modo nativo: en la propia Raspberry Pi

1. Copia el proyecto en la Pi. Por ejemplo, desde la carpeta del proyecto en el PC:

       rsync -a --exclude .git --exclude datos --exclude configuracion.toml --exclude __pycache__ ./ usuario@192.168.1.10:piMonitor/

2. Si tienes piMonitor en marcha en el PC, ciérralo: usa el mismo puerto. Después entra
   en la Pi con un túnel, porque el panel solo admite conexiones del equipo donde se ejecuta:

       ssh -L 8765:127.0.0.1:8765 usuario@192.168.1.10

3. En esa sesión, crea la configuración (solo la primera vez):

       cd piMonitor
       cp configuracion.ejemplo.toml configuracion.toml
       nano configuracion.toml

   Deja `destino_ssh = ""` y pon en `[vigilancia]` lo que quieras vigilar. Para ver los
   contenedores, tu usuario debe tener acceso a Docker (grupo `docker`).

4. Arranca:

       python3 -m pimonitor

   Con la sesión abierta, entra desde el PC en <http://127.0.0.1:8765>. El puerto del PC
   debe ser también el 8765; con otro, el panel responde «Prohibido».

## En los dos modos

- Solo vigila y avisa mientras está en marcha. Ciérralo con Ctrl+C. En modo nativo, si lo
  cortas de otra forma (por ejemplo, cerrando la terminal), puedes perder el último minuto
  del histórico.
- La conexión y lo que se vigila están en `configuracion.toml`, que no se sube a git; los
  intervalos, en `pimonitor/configuracion.py`; los límites, en
  `pimonitor/dominio/politica.py`; el histórico (30 días), en `datos/`.
- Las pruebas no necesitan la Pi: `python3 -m unittest`.

## Arquitectura (DDD)

Las dependencias apuntan siempre hacia el dominio.

| Capa | Contenido |
|---|---|
| `dominio/` | Objetos de valor (`Medicion`, `Inventario`), reglas (`Politica`), agregado de avisos (`Vigilancia`), evento (`Suceso`) y puertos |
| `aplicacion/` | Casos de uso: `VigilarPi`, `ConsultarEstado`, `ConsultarHistorico` |
| `infraestructura/` | Adaptadores: Raspberry Pi (SSH y nativo), SQLite y notificaciones de escritorio |
| `interfaz/` | Servidor web y panel |
| `__main__.py` | Une las piezas |

Para avisar por Telegram, por ejemplo, basta otro adaptador del puerto `Notificador`.

## Consumo en la Pi

Un único `sh` permanente, a través de una sola conexión SSH o en la propia Pi. Cada 5 s lee `/proc`, `/sys` y `vcgencmd`; cada 30 s,
discos, servicios y contenedores (por el socket de Docker, porque `docker ps` es más lento).

En modo nativo, la Pi ejecuta además el propio piMonitor: Python, el servidor web y la base
de datos. Si va justa de memoria, es preferible el modo SSH.
