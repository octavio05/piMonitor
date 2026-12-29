# Modo nativo

## Fecha y resumen

2026-12-29. Implementada, probada y con el visto bueno del usuario. El modo nativo no se ha probado todavía en una Pi real, solo con una Pi simulada.

piMonitor puede ejecutarse en la propia Raspberry Pi, además de en otro equipo que la vigila por SSH. El modo se elige según `destino_ssh` y la terminal lo indica al arrancar.

## Solicitud

La sesión en la que se pidieron los requisitos y se aprobó el plan se interrumpió y no se conserva. No constan la petición literal, los criterios de aceptación aprobados ni las alternativas descartadas. El comportamiento y los motivos de esta ficha se han reconstruido a partir del código, sus comentarios y las pruebas.

## Análisis

No se conserva el análisis inicial. Lo que se desprende del código:

- El guion que se enviaba por SSH sirve igual en local; solo cambia la orden que lo lanza.
- Escribir cada muestra al momento desgasta la tarjeta SD cuando el histórico está en la propia Pi.
- El programa necesita Python 3.11 o posterior (`tomllib`). La Pi tiene 3.13.

## Implementación

| `destino_ssh` | Comportamiento |
|---|---|
| Con valor | Modo SSH. Cada muestra se escribe al momento |
| Vacío, en blanco, ausente o sin sección `[conexion]` | Modo nativo: lee el propio equipo. Si `/proc/device-tree/model` no empieza por «Raspberry Pi», no arranca y explica cómo configurar SSH |

| Archivo | Cambio |
|---|---|
| `pimonitor/infraestructura/raspberry.py` (antes `raspberry_ssh.py`) | Base `_RaspberryPorGuion` con un único `sh` permanente; `RaspberryPorSSH` y `RaspberryNativa` solo aportan la orden. `es_raspberry_pi`, `cerrar()` y límites de tiempo en `GUION` |
| `pimonitor/__main__.py` | Elige el modo y, al salir, detiene la vigilancia, cierra el adaptador y vuelca lo pendiente |
| `pimonitor/configuracion.py` | `destino_ssh` es opcional (`None` en modo nativo); `CADA_ESCRITURA_NATIVO = 60` |
| `pimonitor/infraestructura/sqlite.py` | `MedicionesSQLite` puede agrupar escrituras y ofrece `volcar()` |
| `pimonitor/interfaz/panel.html` | El error de conexión con el programa ya no dice «en este PC» |
| `pimonitor/interfaz/web.py` | Solo el docstring |
| `configuracion.ejemplo.toml`, `README.md` | Explican los dos modos |

### Escrituras en modo nativo

Las muestras se acumulan en memoria y se escriben juntas cuando han pasado 60 s desde el último volcado. También se vuelca antes de cada consulta de mediciones (histórico y último arranque), antes de la limpieza y al cerrar, tanto con Ctrl+C como con `SIGTERM` o si falla la vigilancia. Si una escritura falla, las muestras se conservan para el siguiente intento. Los sucesos se escriben siempre al momento.

El panel pide el histórico cada tantos segundos como resume cada fila, con un máximo de 60. Por eso, **con el panel abierto se escribe más a menudo**: según el código, unos 5 s en el rango de 15 minutos y unos 15 s en el de 1 hora, que es el inicial. La agrupación de 60 s solo se mantiene entera con el panel cerrado o en los rangos de 6 horas o más. No se ha medido.

### Cierre

`cerrar()` se llama desde otro hilo y mata el grupo de procesos del guion, para cortar una petición en curso: así se puede cerrar y volcar aunque un programa esté atascado. No admite peticiones nuevas. El guion usa `timeout --foreground` para que lo que lanza no salga de ese grupo.

### Completado al retomar el trabajo

El comentario de `GUION` daba por hecho un límite de 3 s para cada `systemctl`, pero el código no lo aplicaba. Un `systemctl` atascado agotaba los 30 s de la petición y se perdía todo el inventario. Se añadió el límite, con una prueba que fallaba sin él (`test_un_systemctl_atascado_no_impide_el_inventario`).

Contrapartida, de la que se informó al usuario: si `systemctl` tarda más de 3 s en varias rondas seguidas, el servicio sale como «desconocido» y salta «Servicio parado» aunque solo vaya lento.

### Acceso al panel

Sigue escuchando solo en `127.0.0.1`. En modo nativo se ve desde otro equipo con un túnel SSH que use el 8765 también como puerto local, porque se comprueba la cabecera `Host`. Los pasos están en el `README.md` del proyecto.

## Decisiones

No consta qué alternativas se descartaron.

| Decisión | Motivo |
|---|---|
| El mismo guion y un único `sh` en los dos modos | Cada modo solo aporta la orden que lo lanza; la lectura y su interpretación no se duplican |
| Agrupar las escrituras solo en modo nativo | No desgastar la tarjeta SD |
| Volcar antes de consultar | Que el histórico incluya lo que aún no está en disco |
| Cortar la petición en curso al cerrar | Poder cerrar y volcar aunque un programa esté atascado |
| Límite de 3 s por `systemctl` | Que uno atascado no deje sin inventario |
| Panel solo en `127.0.0.1` | No tiene autenticación |

## Pruebas

| Archivo | Cubre |
|---|---|
| `tests/pi_simulada.py` (nuevo) | Apoyo: archivos de `/proc` y `/sys` y programas falsos; ejecuta el guion real |
| `tests/test_raspberry.py` (nuevo) | Detección de la Pi, orden de cada modo, lectura, inventario, programas atascados y cierre |
| `tests/test_escrituras_agrupadas.py` (nuevo) | Intervalo, volcados, fallos de escritura y concurrencia |
| `tests/test_arranque.py` (nuevo) | El programa completo: elección de modo, cierres, escritura en cada modo y rechazo si no es una Pi |
| `tests/test_configuracion.py` | `destino_ssh` ausente, vacío o no válido |
| `tests/test_swap.py`, `tests/test_leyenda_temperatura.py` | Usan los nombres nuevos del adaptador |

```bash
python3 -m unittest                              # todas
python3 -m unittest tests.test_arranque          # solo un archivo
```

Resultados:

- `python3 -m unittest`: 77 correctas, en 3 ejecuciones.
- Modo SSH con la Pi real: conecta, recibe datos cada 5 s y el inventario completo, guarda el histórico y se reconecta solo al recuperar el acceso.
- Modo nativo: solo con la Pi simulada.

## Pendiente

- Probar el modo nativo en una Pi real.
- Medir el consumo de memoria en la Pi en modo nativo.

Limitaciones que se ven en el código:

- Un corte brusco (apagón, cerrar la terminal, `SIGKILL`) puede perder hasta el último minuto del histórico.
- Con el panel abierto en rangos cortos, la agrupación apenas reduce las escrituras (ver «Escrituras en modo nativo»).
- Un `systemctl` lento puede provocar un falso «Servicio parado».
- El comentario de `GUION` calcula que la orden lenta tarda como mucho 16 s más 3 por servicio, y la petición espera 30. Con cinco o más servicios, si todos los límites se agotan, se supera la espera y se pierde el inventario.
