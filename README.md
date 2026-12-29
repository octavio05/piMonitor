# piMonitor

Panel local, de solo lectura, para vigilar la Raspberry Pi. Usa la clave SSH que ya
tiene este PC; no instala ni cambia nada en la Pi. Solo necesita Python 3 y `ssh`.

    cp configuracion.ejemplo.toml configuracion.toml   # solo la primera vez; pon tus datos
    python3 -m pimonitor            # abre http://127.0.0.1:8765
    python3 -m unittest             # pruebas

Solo vigila y avisa mientras está en marcha. La conexión y lo que se
vigila están en `configuracion.toml`, que no se sube a git; los intervalos, en
`pimonitor/configuracion.py`; los límites, en `pimonitor/dominio/politica.py`; el
histórico (30 días), en `datos/`.

## Arquitectura (DDD)

Las dependencias apuntan siempre hacia el dominio.

| Capa | Contenido |
|---|---|
| `dominio/` | Objetos de valor (`Medicion`, `Inventario`), reglas (`Politica`), agregado de avisos (`Vigilancia`), evento (`Suceso`) y puertos |
| `aplicacion/` | Casos de uso: `VigilarPi`, `ConsultarEstado`, `ConsultarHistorico` |
| `infraestructura/` | Adaptadores: SSH, SQLite y notificaciones de escritorio |
| `interfaz/` | Servidor web y panel |
| `__main__.py` | Une las piezas |

Para avisar por Telegram, por ejemplo, basta otro adaptador del puerto `Notificador`.

## Consumo en la Pi

Una sola conexión SSH permanente. Cada 5 s lee `/proc`, `/sys` y `vcgencmd`; cada 30 s,
discos, servicios y contenedores (por el socket de Docker, porque `docker ps` es más lento).
