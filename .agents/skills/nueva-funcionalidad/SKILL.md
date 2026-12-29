---
name: nueva-funcionalidad
description: Úsala cuando el usuario pida añadir una funcionalidad nueva al proyecto o ampliar de forma apreciable una existente. Coordina requisitos, plan, implementación, pruebas y documentación con los agentes implementador, tester y documentador. No la uses para corregir errores, hacer retoques pequeños ni responder preguntas.
---

# Nueva funcionalidad

Tú coordinas el proceso y eres quien habla con el usuario. Los agentes no ven esta conversación ni pueden preguntarle: dales en cada encargo todo lo que necesiten y traslada al usuario las dudas que devuelvan.

## 1. Requisitos

Asegúrate de entender la solicitud. Consulta antes el código y `docs/features/`, y pregunta al usuario lo que no puedas resolver ahí. No des por supuesto ningún requisito.

Termina con una lista de **criterios de aceptación** comprobables.

## 2. Análisis

Lee `AGENTS.md` y el código afectado. Determina cómo encaja la funcionalidad sin romper lo existente: capas, puertos, datos guardados, interfaz y carga sobre la Raspberry Pi.

## 3. Plan

Presenta al usuario un plan con:

- criterios de aceptación;
- pasos y archivos afectados en cada capa;
- cambios de arquitectura, de datos o dependencias, si los hay;
- decisiones tomadas, alternativas descartadas y riesgos.

**No continúes sin su aprobación expresa.** Si pide cambios, revisa el plan y vuelve a presentarlo; regresa al paso 1 solo si cambian los requisitos.

## 4. Implementación

Encarga el trabajo al agente `implementador`. Pásale el plan aprobado completo, los criterios de aceptación, los archivos afectados y las decisiones del usuario.

Si devuelve dudas, consúltalas con el usuario. Cuando termine, revisa los cambios y comprueba que se ajustan al plan.

## 5. Pruebas

Encarga las pruebas al agente `tester`. Pásale los criterios de aceptación, los archivos modificados y el informe del implementador.

## 6. Correcciones

Si hay fallos, envía el informe del `tester` al `implementador` para que los corrija y después repite las pruebas con el `tester`. Tras 3 intentos sin éxito, detente y explica la situación al usuario.

Nunca se cambia una prueba solo para que pase. Si la prueba es incorrecta, la corrige el `tester`.

## 7. Validación

Ejecuta tú `python3 -m unittest` y presenta al usuario:

- qué se ha hecho y qué criterios se cumplen;
- el resultado real de las pruebas;
- lo que deba comprobar a mano y si hay que reiniciar piMonitor;
- las mejoras propuestas fuera del plan.

Espera a que dé el visto bueno antes de documentar.

## 8. Documentación

Encarga la documentación al agente `documentador`. Pásale la solicitud original, los criterios de aceptación, el resumen del análisis, el plan aprobado y sus cambios, las decisiones con sus motivos, los archivos modificados, el resultado de las pruebas y lo que quede pendiente.
