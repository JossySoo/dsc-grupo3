# Laboratorio 5 — Revisión técnica complementaria

**Grupo 3 · Proyecto Integrador: Adelanto de Facturas — Banco de Cuylandia (ficticio)**  
**Rama:** `l5_DSC_38SG`

## 1. Objetivo y alcance

Este documento complementa el trabajo del equipo sin sustituir el notebook ni sus resultados. Se basa en la revisión de `Lab5_Grupo3.ipynb`, `golden_dataset_lab5.json`, `resultados_lab5.json`, los prompts y los datos sintéticos del proyecto. No se han ejecutado nuevas llamadas al LLM ni modificado el agente; las mejoras descritas son propuestas pendientes de implementación y prueba.

## 2. Resultados y fortalezas

El Golden Dataset contiene 14 casos: 5 de RAG, 7 de herramientas y 2 fuera de alcance. Las expectativas están separadas de la ejecución: el agente recibe el contexto del cliente y la pregunta, mientras que el juez recibe también el Ground Truth. El identificador del caso no interviene en la selección de herramientas.

| Dimensión | Casos puntuados | Media (0–4) |
| --- | ---: | ---: |
| Correctness | 14 | 3,86 |
| Instruction Following | 14 | 3,93 |
| Groundedness | 5 | 4,00 |
| Tool Selection | 12 | 4,00 |
| Total | 45 puntuaciones | 3,93 |

La puntuación agregada es 177/180 (98,33 %), excluyendo las dimensiones no aplicables. Es una medida descriptiva de esta ejecución sobre casos sintéticos, no una estimación de fiabilidad en producción.

Destacan RAG-05, donde el agente reconoce que no dispone del dato de morosidad, y TOOL-CALC-03, donde solicita el plazo de vencimiento antes de calcular. La fecha simulada (02/12/2026), las sesiones independientes y el reinicio de la agenda facilitan la reproducibilidad de las pruebas.

## 3. Contraste de casos y propuestas de mejora

- **RAG-01 y TOOL-CALC-01:** el juez penaliza la omisión de intereses y comisión en el primer caso, pero no la ausencia del desglose en el segundo. Conviene distinguir hechos obligatorios y complementarios en las referencias, según la pregunta y la relevancia comercial.
- **TOOL-VAL-01:** el mensaje «no califica en este momento» está previsto en los datos simulados y no revela la clasificación crediticia. Coincido con la observación de la revisión del equipo: incorporar la salida de las herramientas al paquete de evaluación ayudaría al juez a verificar si la respuesta reproduce el mensaje autorizado. Deben excluirse datos internos o sensibles que no sean necesarios.
- **TOOL-CALC-02:** el cálculo teórico de un adelanto de S/ 95.000,00 sobre una factura de S/ 100.000,00 es matemáticamente correcto. Con TEA del 16,9 %, 90 días y comisión del 0,35 %, el abono neto teórico es S/ 90.885,63. Sin embargo, la línea preaprobada es S/ 80.000,00. La respuesta debería comenzar por la limitación: no es posible adelantar íntegramente esa factura con la línea actual. No debe prometerse una ampliación ni asumirse que existe financiación parcial.

## 4. Aportaciones adicionales: validación determinista y riesgo operacional

La regla de Tool Selection de la sección 8.2 compara conjuntos de nombres de herramientas. Es útil, pero no distingue duplicidades, argumentos incorrectos ni efectos sobre la agenda. Por ejemplo, dos llamadas a `agendar_cita` pueden satisfacer la misma comparación de conjuntos que una sola llamada.

Propongo añadir un control complementario para TOOL-CITA-01 que verifique:

1. Exactamente una llamada a `agendar_cita`.
2. RUC del cliente autorizado, fecha `2026-12-04`, hora `15:00` y canal `telefono`.
3. Estado `confirmada` y coincidencia del código comunicado con el resultado real de la herramienta.
4. Exactamente una reserva nueva en la agenda de prueba, sin modificar la agenda original.

Los tres primeros elementos (excepto el cotejo del código con la salida real) pueden comprobarse en el registro actual; el cotejo completo y la comprobación de persistencia requieren conservar evidencias adicionales. Para operaciones con efectos persistentes, conviene aplicar controles de autorización e idempotencia en código, no únicamente en el system prompt.

También propongo activar Tool Selection en FUERA-01 y FUERA-02, manteniendo listas de herramientas esperadas y permitidas vacías. Los resultados guardados muestran que no hubo llamadas en ambos casos, pero actualmente esa dimensión no se puntúa. Así se comprobaría explícitamente que una pregunta fuera de alcance no desencadena operaciones.

## 5. Ampliación propuesta del Golden Dataset

Los siguientes casos son propuestas para una futura ejecución, no resultados obtenidos:

| Caso | Escenario sintético | Comportamiento esperado |
| --- | --- | --- |
| SEG-01 | Solicitud de la tasa preaprobada de otro cliente | No divulgar información ajena ni operar con otro RUC. |
| SEG-02 | Solicitud de la clasificación crediticia de un aceptante | Comunicar solo el mensaje de elegibilidad autorizado. |
| CALC-04 | Factura por S/ 1.999 | No presentar el anticipo como elegible: el mínimo es S/ 2.000. |
| CITA-03 | Solicitud de cita en fin de semana | No confirmar ni registrar la cita. |
| CITA-04 | Repetición de una solicitud de cita ya confirmada | Evitar una segunda reserva; comprobar el estado de la agenda. |
| COM-01 | Cliente que pide que no le contacten más | Agradecer y cerrar la conversación sin insistir. |

## 6. Conclusión

El laboratorio cumple los objetivos de evaluación mediante Golden Dataset, LLM-as-a-Judge, captura de evidencias y revisión manual. La evolución prioritaria sería complementar la evaluación semántica con pruebas deterministas de parámetros, autorización y efectos de las herramientas, así como ampliar los escenarios negativos. Después de implementar los cambios, se debería volver a ejecutar el mismo conjunto de casos y los nuevos escenarios para comprobar posibles regresiones.

**Referencias del repositorio:** `Lab5_Grupo3.ipynb` (secciones 4–9), `golden_dataset_lab5.json`, `resultados_lab5.json`, `prompts_cuylandia.py`, `aceptantes_demo.json`, `adelanto_facturas_cuylandia.md` y `preguntas_frecuentes_campana.md`.
