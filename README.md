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
   en la Pi con un túnel, porque, si no lo [abres a la red local](#acceso-desde-la-red-local),
   el panel solo admite conexiones del equipo donde se ejecuta:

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

## Despliegue con Jenkins

En lugar de copiar el proyecto a mano, un Jenkins en Docker en tu PC puede instalarlo en la
Pi en modo nativo. El `Jenkinsfile` pasa las pruebas, envía la versión a
`~/piMonitor/versiones/` y la arranca como servicio de usuario, que también se inicia con la
Pi. Si no funciona en 60 s, vuelve a la versión anterior. El histórico se conserva en
`~/piMonitor/datos/`.

Preparación, solo la primera vez:

1. Añade Python a Jenkins, porque la imagen oficial no lo trae y las pruebas lo necesitan. Su
   `docker-compose.yml` debería quedar así:

   ```yaml
   services:
     jenkins:
       build:
         dockerfile_inline: |
           FROM jenkins/jenkins:lts
           USER root
           RUN apt-get update \
               && apt-get install -y --no-install-recommends python3 \
               && rm -rf /var/lib/apt/lists/*
           USER jenkins
       container_name: jenkins
       restart: unless-stopped
       ports:
         - "127.0.0.1:8080:8080"   # solo accesible desde este PC
         - "127.0.0.1:50000:50000" # solo hace falta con agentes externos
       volumes:
         - jenkins_home:/var/jenkins_home

   volumes:
     jenkins_home:
   ```

   `build` sustituye a la línea `image:`. Si ya tenías Jenkins, conserva el nombre de tu
   volumen: ahí están sus trabajos y credenciales. Recréalo desde la carpeta de ese archivo:

       docker compose up -d --build

   Para actualizar Jenkins más adelante: `docker compose build --pull && docker compose up -d`.

2. En el PC, crea una clave solo para Jenkins, sin frase de paso, y autorízala en la Pi:

       ssh-keygen -t ed25519 -N "" -f ~/.ssh/pimonitor_jenkins
       ssh-copy-id -i ~/.ssh/pimonitor_jenkins.pub usuario@192.168.1.10

3. En Jenkins, crea estas credenciales:

   | Identificador | Tipo | Contenido |
   |---|---|---|
   | `pimonitor-ssh` | SSH Username with private key | Tu usuario de la Pi y la clave privada. Marca «Treat username as secret» para que no salga en el registro |
   | `pimonitor-host` | Secret text | La dirección IP de la Pi |
   | `pimonitor-configuracion` | Secret file | Un `configuracion.toml` para la Pi, con `destino_ssh = ""` |

4. Borra del PC la clave privada, que ya está en Jenkins: `rm ~/.ssh/pimonitor_jenkins`.

Para desplegar, pulsa «Construir ahora» en el trabajo de Jenkins. Si has arrancado piMonitor
a mano en la Pi, ciérralo antes: usa el mismo puerto. Para ver el panel sin
[abrirlo a la red local](#acceso-desde-la-red-local), cierra también el del PC, abre el túnel y
entra en <http://127.0.0.1:8765>:

    ssh -L 8765:127.0.0.1:8765 usuario@192.168.1.10

En la Pi, para consultar el estado y el registro, o pararlo:

    systemctl --user status pimonitor
    journalctl --user -u pimonitor
    systemctl --user stop pimonitor            # hasta que se reinicie la Pi
    systemctl --user disable --now pimonitor   # hasta el próximo despliegue

Ten en cuenta:

- En modo nativo nadie te avisa si se cae la Pi, porque piMonitor cae con ella.
- Quien controle Jenkins puede entrar en la Pi. Por eso el `docker-compose.yml` de arriba
  publica sus puertos solo en tu PC.

## Acceso desde la red local

Es opcional y sirve en los dos modos. Sin ello, el panel solo se abre desde el equipo donde se
ejecuta o con un túnel SSH, que sigue funcionando en cualquier caso.

1. Añade esta sección a la configuración:

   ```toml
   [red]
   abierta = true
   ```

   Dónde añadirla:

   - Si lo arrancas a mano, en el `configuracion.toml` de ese equipo.
   - Con Jenkins, en el archivo de la credencial `pimonitor-configuracion`: súbelo de nuevo con
     la sección añadida.

2. Reinicia piMonitor o, con Jenkins, vuelve a desplegar.

3. Entra desde cualquier equipo de la red en `http://192.168.1.10:8765`, con la IP del equipo
   donde corre piMonitor: la Pi en modo nativo, tu PC en modo SSH.

También puedes probar con el nombre de ese equipo, solo o acabado en `.local` (por ejemplo,
`http://raspberrypi.local:8765`), si tu red lo reconoce. Con cualquier otro nombre, el panel
responde «Prohibido».

Ten en cuenta:

- **No hay contraseña.** Cualquiera que esté en tu red, invitados incluidos, verá el panel.
  Es de solo lectura: no permite cambiar nada.
- No abras el puerto 8765 en el router. Por si acaso, piMonitor rechaza las conexiones que
  llegan desde direcciones IP públicas.
- Si cambia la IP de ese equipo, no hay que tocar la configuración: basta entrar con la nueva.
  Reservarle una fija en el router solo es más cómodo, por ejemplo para guardarla en favoritos.
- Si no carga, puede que debas permitir el puerto 8765 (TCP) en el cortafuegos de ese equipo.

## En los dos modos

- Solo vigila y avisa mientras está en marcha. Ciérralo con Ctrl+C. En modo nativo, si lo
  cortas de otra forma (por ejemplo, cerrando la terminal), puedes perder el último minuto
  del histórico.
- La conexión, el acceso desde la red y lo que se vigila están en `configuracion.toml`, que
  no se sube a git; los intervalos, en `pimonitor/configuracion.py`; los límites, en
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
