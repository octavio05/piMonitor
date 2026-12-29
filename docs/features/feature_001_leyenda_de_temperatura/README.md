# Leyenda de temperatura

## Fecha y resumen

2026-12-28. Probada y con el visto bueno del usuario.

El panel tiene un desplegable, «Leyenda de temperatura», con todos los textos que pueden salir bajo el número de la tarjeta «Temperatura», cuándo sale cada uno, cuál tiene prioridad y desde qué temperatura cambia el color del número.

## Solicitud

> crea una nueva funcionalidad para mostrar la leyenda de lo que puede aparecer en la caja de "Temperatura". Se debe mostrar el texto que puede aparecer y las condiciones en las que aparece

Criterios de aceptación, todos cumplidos:

1. La leyenda muestra los seis textos, sus condiciones y el orden de prioridad.
2. Tarjeta y leyenda usan los mismos textos, definidos en un solo sitio.
3. La tarjeta muestra lo mismo que antes en cada caso.
4. Los límites de color salen de la configuración.
5. La leyenda sigue abierta y con el foco al actualizarse los datos cada 5 s.
6. Funciona con teclado, en pantalla estrecha y en claro y oscuro.

## Análisis

- El texto de la tarjeta lo decidía una función JavaScript, `energia(v)`, en `panel.html`, a partir de los bits de `vcgencmd get_throttled`. No se podía probar con `unittest`, y una leyenda escrita aparte habría duplicado los textos.
- Las tarjetas se reconstruyen cada 5 s.
- No hacen falta consultas nuevas a la Pi.

## Implementación

| Archivo | Cambio |
|---|---|
| `pimonitor/dominio/energia.py` (nuevo) | Enum `EstadoEnergia`: seis estados en orden de prioridad, con `mascara`, `texto` y `cuando`; `EstadoEnergia.desde(bits)` elige el que corresponde |
| `pimonitor/dominio/medicion.py` | Propiedad `Medicion.energia`; `tension_baja` se deriva de ella |
| `pimonitor/aplicacion/consultas.py` | En el JSON, `medicion.energia` pasa de número a texto; clave raíz nueva `leyenda_energia` |
| `pimonitor/interfaz/panel.html` | `<details class="caja leyenda">` fijo, fuera de `#vivo`; desaparece la función `energia` |
| `tests/test_leyenda_temperatura.py` (nuevo) | 14 pruebas |

Los textos y sus condiciones están en `energia.py`. El panel solo escribe las frases fijas del desplegable y rellena la tabla y los límites con lo que recibe de `/api/estado`.

El `texto` de cada estado es parte de lo que ve el usuario: cambiarlo en el dominio cambia a la vez la tarjeta y la leyenda.

### Diferencias con el plan

- El título es «Leyenda de temperatura», a petición del usuario; se había propuesto «Qué puede aparecer en Temperatura». Fue su único cambio al plan.
- El desplegable del histórico recibió `id="historico"`: se localizaba con `querySelector('details')` y ahora hay dos.

### Mejoras añadidas después, pedidas por el usuario

Las dos están en `panel.html`.

- `ciclo()` distingue dos fallos. Si la petición no llega, muestra «piMonitor no está en marcha en este PC». Si hay respuesta pero no se puede mostrar (estado HTTP de error o datos que el panel no entiende), pide reiniciar piMonitor y recargar la página, y deja el detalle en la consola. Motivo: `panel.html` se lee en cada petición y Python no, así que el panel nuevo con el programa antiguo en marcha mostraba por error el primer mensaje.
- El límite de aviso rotulado en la gráfica de temperatura se escribe con coma decimal.

## Decisiones

| Decisión | Motivo | Descartado |
|---|---|---|
| Reglas y textos en el dominio | Se pueden probar, y tarjeta y leyenda no se contradicen | Escribir la leyenda solo en el HTML |
| Desplegable fuera de las tarjetas | Dentro se cerraría al reconstruirse cada 5 s | Ponerlo dentro de la tarjeta |
| Desplegable fuera de `#vivo` | Para que no se atenúe sin conexión | |
| Incluir los colores del número | Propuesto en el plan y aprobado | |

El orden de los miembros de `EstadoEnergia` importa: es la prioridad. Además, el aviso «Alimentación insuficiente» depende de que el estado sea `TENSION_BAJA`; si dejara de ser el primero, otro estado podría taparlo y cambiaría cuándo se avisa.

## Pruebas

`tests/test_leyenda_temperatura.py` cubre:

- El estado que corresponde a cada bit, la prioridad entre varios, los bits sin significado y la falta de dato.
- Que el aviso de alimentación solo depende de la tensión baja actual, y que se abre y se resuelve.
- El JSON de `ConsultarEstado`: textos, leyenda completa y ordenada, límites de la configuración y leyenda sin medición.
- La interpretación de la respuesta de `vcgencmd`.
- El recorrido hasta la respuesta web, con un doble de la Pi y SQLite temporal, también sin conexión.
- Que `panel.html` no repite los textos del dominio.

```bash
python3 -m unittest                                  # todas
python3 -m unittest tests.test_leyenda_temperatura   # solo estas
```

Resultados:

- `python3 -m unittest`: 21 correctas (las 7 anteriores, sin cambios, y las 14 nuevas).
- Comprobación puntual en Chrome con datos simulados: criterios 5 y 6 y las dos mejoras (funcionamiento normal, datos incompatibles, error 500, recuperación y programa parado). No hay prueba automática permanente porque requiere navegador.
- Con la Pi real, tras reiniciar el programa: conectada, texto «La CPU se frenó desde el arranque» incluido en la leyenda y límites de 75 y 80 °C.

## Pendiente

No comprobado: lector de pantalla, otros navegadores y un móvil físico.

Limitaciones que se ven en el código:

- La tabla y los límites se rellenan con la primera respuesta de `/api/estado`. Si la página se carga sin que el programa responda, salen vacíos.
- El color del número usa solo `temperatura_aviso` y `temperatura_critica`. El aviso «Temperatura alta» de la cabecera, una vez abierto, se mantiene hasta bajar de `temperatura_vuelta` (72 °C), así que puede seguir activo con el número ya en color normal. La leyenda describe solo el color.
- Las cifras de las condiciones (4,63 V y 80 °C) son texto fijo en `energia.py`, no salen de la configuración.
