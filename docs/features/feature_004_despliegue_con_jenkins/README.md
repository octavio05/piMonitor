# Despliegue con Jenkins

## Fecha y resumen

2026-12-29. Implementado y probado con una Pi simulada. Falta el primer despliegue real.

Un Jenkins en Docker en el PC prueba piMonitor y lo instala en la Raspberry Pi, en modo nativo, como servicio de usuario de systemd.

## Solicitud

El usuario preguntó si su Jenkins podía encargarse del «despliegue» a la Raspberry Pi, y si también podía crear el servicio. Aprobó preparar el `Jenkinsfile`, el servicio y la imagen de Jenkins con Python. Después pidió no incluir un Dockerfile en el proyecto y explicar en el README cómo debe quedar el `docker-compose.yml` de Jenkins.

## Análisis

- La imagen oficial de Jenkins no trae Python, necesario para las pruebas, ni `rsync`; sí `git`, `ssh` y `tar`. No está el plugin `ssh-agent`, así que la clave se usa con `withCredentials`.
- `configuracion.RAIZ` es la carpeta real del código. Por eso cada versión lleva su `configuracion.toml` y un enlace a la carpeta `datos/` compartida.
- La Pi permite limitar la memoria de un servicio de usuario y ejecutar `loginctl enable-linger` sin `sudo`.

## Implementación

| Archivo | Contenido |
|---|---|
| `Jenkinsfile` | Etapa Pruebas y etapa Desplegar: envía el código con `git archive` y la configuración, y ejecuta `activar.sh` en la Pi |
| `despliegue/activar.sh` | Se ejecuta en la Pi: comprueba, activa la versión, espera a que funcione y, si no, vuelve atrás |
| `despliegue/pimonitor.service` | Servicio de usuario, con `MemoryMax=80M` y prioridad baja |
| `README.md` | Preparación de Jenkins, credenciales y uso |

En la Pi:

```
~/piMonitor/
  actual -> versiones/<versión>
  datos/                          histórico, común a todas las versiones
  versiones/<build>-<commit>/     código, configuracion.toml y enlace a datos/
```

`activar.sh` valida antes del cambio la configuración, que `destino_ssh` esté vacío y que el equipo sea una Pi. Después cambia el enlace `actual`, instala la unidad y reinicia. Da la versión por buena tras tres comprobaciones seguidas con el servicio activo y `conectado: true`, en un máximo de 60 s. Si falla o se interrumpe, restaura la anterior; si no había, deja el servicio parado. Conserva las 3 versiones más recientes, además de la activa y la anterior.

## Decisiones

| Decisión | Motivo |
|---|---|
| Lanzarlo a mano, sin disparadores | Que un `push` no cambie la Pi sin que el usuario lo decida |
| Servicio de usuario, instalado por el despliegue | No necesita `sudo` y se actualiza con el código |
| Configuración y dirección de la Pi en credenciales de Jenkins | El repositorio es público |
| Una carpeta por versión, con su configuración | La vuelta atrás recupera código y configuración a la vez |
| Clave SSH solo para Jenkins | Se puede retirar sin afectar al acceso del usuario |
| Python en el `docker-compose.yml` de Jenkins (`dockerfile_inline`), no en un Dockerfile del proyecto | Petición del usuario |
| `set +x` y paquete en un archivo temporal | No mostrar las órdenes en el registro y detectar fallos de `git archive` |

## Pruebas

`tests/test_despliegue.py` ejecuta los guiones reales en un HOME temporal con programas falsos: comprobaciones previas, activación, vuelta atrás, conservación de datos, unidad y etapa Desplegar completa.

- `python3 -m unittest`: 110 correctas en el PC y en una imagen de Jenkins con Python 3.13.
- Con el código roto a propósito en 16 sitios, las pruebas detectaron los 16 fallos.
- El `Jenkinsfile` se validó en un Jenkins temporal con los mismos plugins.
- El `docker-compose.yml` del README construye correctamente la imagen.

## Pendiente

- Primer despliegue real: credenciales, servicio y arranque tras reiniciar la Pi.
- Medir la memoria y ajustar `MemoryMax`.

Limitaciones:

- En modo nativo no hay avisos si se cae la Pi, ni en el escritorio del PC.
- Quien controle Jenkins puede entrar en la Pi con el usuario configurado.
- Los errores de `ssh` o de `activar.sh` pueden mostrar el usuario en el registro si su credencial no se marca como secreta.
- La vuelta atrás reinicia la versión anterior, pero no comprueba que llegue a dar datos.
