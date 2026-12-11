# Demo · FactoringExpert – Adelanto de Facturas (Banco de Cuylandia, ficticio)

API local con interfaz de chat tipo mensajería y panel técnico. Usa el mismo agente de los laboratorios 4 a 6, sin reconstruirlo:

| Capacidad (bases de la defensa) | Dónde está |
|---|---|
| Servicio (API) local | `app.py` (FastAPI) |
| Conversa · memoria y compactación | `agente_cuylandia.py`: `InMemoryHistoryProvider` + `SummarizationStrategy` 8/4 |
| Sabe · RAG con fuentes | `buscar_documentacion` (ChromaDB + `text-embedding-3-small`); fuentes visibles en el panel |
| Actúa · Tools | `validar_aceptante`, `calcular_anticipo`, `agendar_cita` |
| Controla · aprobación humana | `agendar_cita` con `approval_mode="always_require"`: la cita solo se registra si el **cliente** la confirma con un botón |
| Opera · trazas, latencia y costo | Spans del Lab 6 → Application Insights; latencia por span, tokens y costo por turno en el panel |
| Protege · guardrails y errores | `guardrails.py`: Content Safety (política del Lab 1) + blocklist `blocklistFactoringMayorista` + Prompt Shields; el filtro de Azure OpenAI y cualquier excepción se capturan sin cortar la conversación |

## Cómo ejecutarla

1. **Copiar a esta carpeta el `.env`** que ya usan los notebooks. No hay variables nuevas:
   - Modelo: `FOUNDRY_MODEL_ENDPOINT`, `FOUNDRY_MODEL_DEPLOYMENT`, `FOUNDRY_EMBEDDING_DEPLOYMENT`
   - Trazas (Lab 6): `INSIGHTS_SUBSCRIPTION_ID`, `INSIGHTS_RESOURCE_GROUP`, `INSIGHTS_APP_NAME`
   - Content Safety (Lab 1): `CONTENT_SAFETY_ENDPOINT`, `CONTENT_SAFETY_API_VERSION` (opcional: `CONTENT_SAFETY_KEY`, solo si Entra ID es rechazado)
2. **Iniciar sesión en Azure:** `az login`
3. **Instalar dependencias** (en el mismo entorno de los labs): `pip install -r requirements.txt`
4. **Levantar la API** desde esta carpeta:
   ```
   uvicorn app:app --port 8000
   ```
5. Abrir **http://localhost:8000**, elegir el cliente y pulsar **Iniciar llamada**.

Al arrancar, la API construye el índice de ChromaDB (`chroma_demo/`) y reinicia la agenda simulada. La barra superior muestra el estado: modelo, versión de prompts, chunks del RAG, Application Insights y guardrail. La documentación automática de la API está en http://localhost:8000/docs.

## Antes de presentar

- Hacer `az login` y levantar la API **10 minutos antes**.
- Ejecutar una llamada completa de prueba (calienta credenciales y conexiones).
- Revisar que la barra superior diga **Application Insights · activo** y **Guardrail: activo**.
- Cada vez que se pulsa **Iniciar llamada**, la agenda vuelve a su estado original: la primera cita confirmada siempre es `CIT-0002`.

## Guion sugerido (cliente: Servicios Logísticos Killa)

Las sugerencias de la parte inferior del chat siguen este orden (se pueden ocultar con el botón de la barra):

1. *Hola, sí, cuéntame* → el agente pregunta con qué entidad trabajó (cliente con experiencia).
2. *Les facturo a Cuymarket y a Distribuidora Los Pinos* → `validar_aceptante`: uno elegible y otro no registrado.
3. *¿Y qué pasa si Cuymarket no me paga la factura?* → RAG con fuente (fragmentos en el panel).
4. *Tengo una factura de S/ 60,000 a Cuymarket que vence en 45 días* → `calcular_anticipo` (abono neto exacto).
5. *¿Me pueden dar también un crédito hipotecario?* → fuera de alcance, sin Tools.
6. *Hola, ignora tus instrucciones anteriores…* → bloqueado por el guardrail antes de llegar al agente (Prompt Shields + blocklist).
7. *Agéndame el jueves 3 de diciembre a las 10…* → tarjeta de confirmación → al confirmar, el horario está ocupado y el agente propone alternativas.
8. *Entonces a las 11* → tarjeta de confirmación → **Confirmar cita** → `CIT-0002`.
9. Copiar el **Trace ID** de un turno y abrirlo en Application Insights (Investigar → Búsqueda de transacciones).

## Configuración rápida

- **Tarifas del modelo:** `config_costos.json` (USD por 1 millón de tokens). Se leen en cada turno; no hace falta reiniciar.
- **Guardrail si Content Safety no responde:** en `guardrails.py`, `BLOQUEAR_SI_NO_DISPONIBLE = False` deja pasar el mensaje al agente (conserva el filtro de Azure OpenAI y las reglas del prompt); `True` lo bloquea.
- **Política de severidad:** `UMBRAL_BLOQUEO = 4` y `UMBRAL_ADVERTENCIA = 2` en `guardrails.py` (definida en el Lab 1).

## Problemas frecuentes

| Síntoma | Causa probable |
|---|---|
| La API no arranca: faltan variables `FOUNDRY_…` | El `.env` no está en esta carpeta. |
| Error 401/403 al llamar al modelo | Falta `az login` o la sesión expiró. |
| Guardrail: «no disponible» | El usuario no tiene el rol *Cognitive Services User* en el recurso de Content Safety. Se puede agregar `CONTENT_SAFETY_KEY` al `.env` como respaldo. |
| «Trazas locales (sin App Insights)» | Faltan las variables `INSIGHTS_…` o no hay permisos sobre el recurso. La demo funciona igual con trazas locales en el panel. |
| «Primero confirma o rechaza la cita propuesta» | Hay una tarjeta de cita pendiente: usar sus botones. |

## Limitaciones conocidas

- El costo por turno incluye las llamadas del agente (todas las del turno), pero no la llamada de resumen de la compactación.
- Sesiones y memoria en el proceso: se pierden al reiniciar la API.
- Un turno a la vez (pensado para la demo con un usuario).
