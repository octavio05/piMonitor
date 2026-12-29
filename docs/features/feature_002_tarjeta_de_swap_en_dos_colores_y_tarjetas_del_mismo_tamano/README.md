# Tarjeta de swap en dos colores y tarjetas del mismo tamaño

## Fecha y resumen

2026-12-28. Probada y con el visto bueno del usuario.

La tarjeta «Swap en uso» distingue el tamaño real de los datos en swap de lo que ocupan de verdad (en la RAM y en la tarjeta SD), con dos colores en la barra y una leyenda con las cifras. Además, todas las tarjetas superiores tienen el mismo ancho y alto.

## Solicitud

El usuario preguntó por un botón para liberar swap. Se descartó y se acordó explicar mejor la tarjeta. Sus peticiones:

> y si la mantenemos como está, pero marcamos de un color el tamaño real y de otr el tamaño comprimido? y en la misma tarjeta mostrar una leyenda de colores de que es cada cosa

> habia pensado mas bien en dos colores. uno con el tamaño real (670) y otro, que se encajará dentro del real, que será el copmrimido (comprimido ram + tarjeta sd)

> también ajusta el resto de tarjetas para que queden todas del mismo tamaño

> quita los "en"

La última se refiere al desglose de la leyenda.

Criterios de aceptación, todos cumplidos:

1. La tarjeta mantiene el título «Swap en uso» y el número grande.
2. Barra y leyenda usan los mismos dos colores, cada cifra lleva su nombre («Tamaño real: X MB», «Ocupa: X MB (Y RAM + Z SD)») y la suma cuadra.
3. Se actualiza cada 5 s y se distingue en claro, oscuro y pantalla estrecha.
4. Si faltan los datos, se ve como antes (un color y «de X MB»).
5. Todas las tarjetas superiores tienen el mismo ancho y alto.

## Análisis

- La swap de la Pi es zram (memoria comprimida en la RAM), con una parte trasladada a la tarjeta SD (`backing_dev` es `/dev/loop0`). Que esté ocupada es normal.
- El dato está en `/sys/block/zram0`: el tercer campo de `mm_stat` son los bytes de RAM que ocupa, y el primero de `bd_stat`, las páginas de 4 KiB que hay en la SD. Se leen sin permisos especiales.

## Implementación

| Archivo | Cambio |
|---|---|
| `pimonitor/infraestructura/raspberry_ssh.py` | La orden `F` emite `zram_ram` y `zram_sd` usando solo órdenes internas de `sh`; `interpretar_lectura` los convierte a MiB (el panel los rotula «MB») |
| `pimonitor/dominio/medicion.py` | `Lectura.swap_en_ram`, `Lectura.swap_en_sd` y `Medicion.swap_ocupada` (la suma de ambas) |
| `pimonitor/aplicacion/consultas.py` | Claves nuevas en el JSON: `swap_ocupada`, `swap_en_ram` y `swap_en_sd` |
| `pimonitor/interfaz/panel.html` | Funciones `datoSwap` y `color`, parámetro `dentro` en `dato` y `grid-auto-rows:1fr` en `.datos` |
| `tests/test_swap.py` (nuevo) | 17 pruebas |

Si no se puede leer `mm_stat`, los tres valores quedan sin dato y la tarjeta se ve como antes. Si hay `mm_stat` pero no `bd_stat`, la parte de la SD es 0.

No cambian las gráficas, el histórico, SQLite, los avisos ni nada en la Pi.

## Decisiones

| Decisión | Motivo | Descartado |
|---|---|---|
| Explicar mejor la tarjeta | Que la swap esté ocupada es normal | Botón para vaciar la swap (`swapoff`): los datos sin comprimir no caben en la RAM disponible y podría bloquear la Pi |
| | Es de uso muy ocasional y no compensa lo que exige | Botón para reiniciar contenedores: rompería el «solo lectura» y obligaría a proteger la web |
| Dos colores: tamaño real y, dentro, lo ocupado; el desglose RAM y SD va en el texto | Preferencia del usuario; más fácil de leer | Tres colores (RAM, SD y real) |
| «Ocupa» en la leyenda | No se ha confirmado que la parte de la SD se guarde comprimida | «Comprimido» |
| La cifra de la SD sale por diferencia tras redondear | Para que la suma cuadre; a cambio, puede desviarse 1 MB | Redondear cada parte por separado |
| `--s1` (azul) para el tamaño real y `--s2` (naranja) para lo ocupado, con 2 px de separación | Son los colores del panel que no indican un estado; la separación marca el límite sin depender del tono | Colores de aviso o error |
| Desglose sin «en» | Pedido por el usuario; la línea cabe entera en más anchos | |

## Pruebas

`tests/test_swap.py` cubre:

- La suma en el dominio, el cero como dato válido, la falta de datos y que no influye en los avisos.
- La interpretación de la respuesta de la Pi, con datos reales, archivos ausentes, zram vacía y una línea cortada (cuenta como Pi inaccesible).
- El guion, ejecutado con el `sh` del PC y una carpeta que imita a `zram0`.
- El JSON de `ConsultarEstado`: claves nuevas y anteriores.
- El recorrido hasta la respuesta web con SQLite temporal, y que el histórico guarda lo mismo que antes.

```bash
python3 -m unittest                    # todas
python3 -m unittest tests.test_swap    # solo estas
```

Resultados:

- `python3 -m unittest`: 38 correctas (21 anteriores y 17 nuevas).
- Comprobación puntual en Chrome con datos simulados: 64 comprobaciones correctas, entre 280 y 1600 px, en claro y oscuro y con simulación de daltonismo. No hay prueba automática permanente del aspecto.
- Lectura probada en la Pi con su `sh` (dash), sin errores.
- Tras reiniciar el programa, con datos reales: tamaño real 599 MB; ocupa 291 MB (120 RAM + 171 SD).

## Pendiente

Limitaciones conocidas:

- La línea «Ocupa» se parte en dos en algunos anchos por debajo de 1140 px (por ejemplo, 1000 px).
- Con la swap a cero queda una marca de 2 px casi invisible.
- Si lo ocupado supera al tamaño real, el naranja tapa el azul; las cifras siguen siendo correctas.
- Sin percepción de color, en modo oscuro los dos cuadros de la leyenda se ven casi iguales.
- Cuando hay datos de zram, la swap total ya no aparece como texto: solo la representa la barra entera.

No comprobado: otros navegadores, zoom ni un móvil físico.
