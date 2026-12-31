# Acceso desde la red local

## Fecha y resumen

2026-12-31. Implementado, probado y validado por el usuario. El acceso desde otro equipo de la red todavía no se ha comprobado con la Pi real (ver «Pendiente»).

El panel puede abrirse desde otros equipos de la red local, sin contraseña, con una sección opcional de `configuracion.toml`:

```toml
[red]
abierta = true
```

Sirve en los dos modos. Sin ella, el panel solo se abre desde el equipo donde se ejecuta o con un túnel SSH.

## Solicitud

El usuario accedía al panel de la Pi (modo nativo) con un túnel SSH (`ssh -N`) y quería acceso desde toda su red local.

Criterios de aceptación:

1. Sin `[red]` o con `abierta = false`: escucha en `127.0.0.1` y solo admite como `Host` `127.0.0.1` y `localhost`, con el puerto.
2. Con `abierta = true`: escucha en `0.0.0.0` y admite, con el puerto exacto, cualquier IPv4 literal, `localhost` y el nombre del equipo, solo o con `.local`, sin distinguir mayúsculas. Sin contraseña.
3. Otro `Host`: 403.
4. Clientes con IP de origen pública (`is_global`): 403. Se admiten las privadas, las de loopback y `100.64.0.0/10`.
5. Siguen funcionando el túnel y `activar.sh`.
6. Con `[red]` mal escrita no arranca y explica el motivo.

Además, las conexiones inactivas se cortan a los 10 s.

## Análisis

- El panel solo escuchaba en `127.0.0.1` y comprobaba la cabecera `Host`; no tenía autenticación y solo permite leer.
- La comprobación de `Host` impedía también compartir el túnel con `ssh -g`: los demás equipos llegaban con un nombre no admitido.
- `despliegue/activar.sh` consulta `http://127.0.0.1:8765/api/estado`, así que el servidor debe seguir contestando en esa dirección.

## Implementación

| Archivo | Cambio |
|---|---|
| `pimonitor/configuracion.py` | Sección opcional `[red]`; `Configuracion.red_abierta`, `False` por defecto. Si la sección está, `abierta` es obligatoria y booleana, y no admite otras claves |
| `pimonitor/interfaz/web.py` | Dirección de escucha según `red_abierta`, validación de `Host` y de la IP de origen, y `timeout = 10` |
| `pimonitor/__main__.py` | Pasa `red_abierta` al servidor y, si está abierta, escribe una segunda línea con la forma de la dirección de red (no averigua la IP) |
| `configuracion.ejemplo.toml` | Sección `[red]` comentada |
| `README.md`, `AGENTS.md` | Uso y restricción de la web |
| `tests/test_red.py` (nuevo), `tests/test_arranque.py`, `tests/test_configuracion.py` | Pruebas |

Sin cambios en el dominio, SQLite, `panel.html`, `activar.sh` ni el `Jenkinsfile`.

Detalles del comportamiento que no se ven en los criterios:

- Las comprobaciones de IP de origen y de `Host` se hacen en las peticiones `GET`, las únicas que se atienden. Los demás métodos reciben 501.
- El rechazo por IP de origen se aplica también con la red cerrada, aunque entonces solo se escucha en `127.0.0.1`.
- El nombre del equipo se lee al arrancar: si cambia, hay que reiniciar. Si su primera etiqueta es `localhost` o está vacía, no se añade ningún nombre.
- El límite de 10 s se aplica en los dos casos, con la red abierta o cerrada.

Diferencias con el primer plan: no hay contraseña ni lista de direcciones (ver «Decisiones»).

## Decisiones

### Evolución

1. **Primer plan: contraseña** (HTTP Basic con hash scrypt). El usuario la descartó: controla su red y el panel es de solo lectura.
2. **Lista `direcciones`** con las IP o nombres del equipo. Se implementó y se sustituyó antes de cualquier commit: el usuario cuestionó que hubiera que poner la IP de la Pi.
3. **`abierta = true`**, la actual. El DNS rebinding necesita un nombre de dominio ajeno, así que aceptar cualquier IP literal es igual de seguro que enumerarlas y no hay que mantener la IP.

### Elecciones

| Decisión | Motivo |
|---|---|
| Sin contraseña | La red la controla el usuario y el panel no permite cambiar nada |
| Red cerrada por defecto | Sin `[red]`, el panel sigue siendo solo local |
| Aceptar cualquier IPv4 literal | No permite DNS rebinding y sigue valiendo si cambia la IP |
| Escuchar en `0.0.0.0` y no en la IP concreta | Conserva el túnel y `activar.sh`, y puede arrancar antes de tener IP |
| Rechazar clientes con IP pública | Protección añadida por si se abre el puerto en el router |

### Alternativas descartadas

| Alternativa | Motivo |
|---|---|
| Proxy como Caddy | Otro programa en una Pi con poca memoria |
| HTTPS propio | Avisos de certificado en cada dispositivo |
| Compartir el túnel con `ssh -g` | La comprobación de `Host` lo impedía |

## Pruebas

| Archivo | Cubre |
|---|---|
| `tests/test_red.py` (nuevo) | Red cerrada y abierta, `Host` admitidos y rechazados, IP de origen en los límites de cada intervalo, nombres del equipo, conexiones inactivas y `activar.sh` contra el servidor real (se omite sin `curl`) |
| `tests/test_arranque.py` | El programa completo: mensaje con la red abierta, silencio con la red cerrada y rechazo de una `[red]` no válida |
| `tests/test_configuracion.py` | Valores de `[red]`, errores y que el ejemplo sea válido al descomentar la sección |

Las IP de origen se simulan y las conexiones no salen del equipo: `127.0.0.2` hace de IP de red, porque solo contesta si el servidor escucha en todas las direcciones.

La numeración de criterios de los docstrings de `test_red.py` no coincide del todo con la de esta ficha: el túnel y `activar.sh` figuran allí como criterio 4 y aquí son el 5.

```bash
python3 -m unittest                    # todas
python3 -m unittest tests.test_red     # solo las del servidor en red
```

Resultado: `python3 -m unittest`, 137 correctas, 27 de ellas de esta funcionalidad.

## Pendiente

A mano, por el usuario; nada de esto se ha hecho aún:

- Añadir `[red]` a la configuración de la Pi y a la credencial `pimonitor-configuracion`, y desplegar.
- Comprobar el acceso desde el móvil u otro equipo.
- Comprobar el cortafuegos.
- Comprobar que el router no tiene abierto el 8765.

Riesgos y límites:

- Cualquiera en la red, invitados incluidos, ve el panel, y el tráfico va sin cifrar.
- Solo IPv4.
- El rechazo de IP públicas no sirve si un intermediario sustituye la IP de origen por una privada.
- Con la red abierta, si el nombre del equipo no se resuelve en él, el arranque puede retrasarse unos segundos, porque `http.server` llama a `getfqdn` (3,9 s medidos con un nombre simulado).
- Si el equipo tiene dominio (`mipi.casa.lan`), se admiten ese nombre y `mipi.local`, pero no `mipi` a secas.
- El límite de 10 s es por inactividad, no por duración total, y no hay límite de conexiones simultáneas (según el código; no se ha probado bajo carga).
