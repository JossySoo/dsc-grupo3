# Lineamientos del Laboratorio 6

**PROGRAMA DE FORMACIÓN**  
**DATA SCIENTIST COGNITIVE**

**Monitoreo y trazabilidad del agente con OpenTelemetry y Application Insights**

> **Propósito del laboratorio**  
> Continuar el Proyecto Integrador incorporando **spans** al agente que ya desarrollaron, para observar sus **traces** en **Azure Application Insights**. Registrarán entradas, salidas, latencias, tokens y errores del **agente**, las **Tools** y el **RAG**.

## 1. Validación del laboratorio anterior

Antes de comenzar, comprueben que su notebook principal conserva:

- [ ] Agente con **system prompt, memoria y compactación**.
- [ ] **RAG con ChromaDB local** y embeddings de Azure.
- [ ] **Tools simuladas** integradas y funcionando.
- [ ] Pruebas y evaluación del **Laboratorio 5**.

**Importante:** continúen con **el mismo agente de su Proyecto Integrador**. No necesitan crear otro agente, rehacer el RAG ni desplegar recursos nuevos. El agente de clima es **solo un ejemplo para aprender a instrumentar**; no es parte de la entrega.

## 2. Configurar el monitoreo en Application Insights

### A. Preparar el entorno

Si falta alguna dependencia, instálenla en el entorno Python que utilizan en VS Code:

```bash
pip install agent-framework-openai chromadb azure-identity python-dotenv pydantic microsoft-opentelemetry azure-mgmt-applicationinsights
```

Conserven las variables de su `.env` anterior (endpoints y deployments) y **agreguen estas tres variables** para conectarse al recurso compartido del curso:

```dotenv
# Conservar sus variables FOUNDRY_MODEL_* existentes.
INSIGHTS_SUBSCRIPTION_ID="0e5e8777-b453-40a6-9c19-959f3df2c2c8"
INSIGHTS_RESOURCE_GROUP="dsc_c01"
INSIGHTS_APP_NAME="insightscourse"
```

Utilicen la misma identidad de Azure autenticada mediante `az login` y `DefaultAzureCredential`. **No agreguen API Keys ni credenciales** al notebook ni suban el archivo `.env` al repositorio. No modifiquen el recurso compartido ni sus permisos.

### B. Configuración de clase (reutilizar)

Ejecuten este bloque **una sola vez por kernel**, antes de crear el cliente y el agente. Es la misma configuración vista en clase.

```python
# Librerías utilizadas en clase
import os
import time
import chromadb
from dotenv import load_dotenv
from agent_framework.openai import OpenAIChatClient
from azure.identity import DefaultAzureCredential
from typing import Annotated
from pydantic import Field
from agent_framework import tool, Agent
from pathlib import Path
from chromadb.utils import embedding_functions
from microsoft.opentelemetry import use_microsoft_opentelemetry
from azure.mgmt.applicationinsights import ApplicationInsightsManagementClient
from opentelemetry import trace

load_dotenv()
endpoint_llm = os.getenv("FOUNDRY_MODEL_ENDPOINT")
model_llm = os.getenv("FOUNDRY_MODEL_DEPLOYMENT")
version_llm = os.getenv("FOUNDRY_MODEL_VERSION")

SUBSCRIPTION_ID = os.environ["INSIGHTS_SUBSCRIPTION_ID"]
RESOURCE_GROUP = os.environ["INSIGHTS_RESOURCE_GROUP"]
APP_INSIGHTS_NAME = os.environ["INSIGHTS_APP_NAME"]

os.environ["AZURE_EXPERIMENTAL_ENABLE_GENAI_TRACING"] = "true"
os.environ["OTEL_SEMCONV_STABILITY_OPT_IN"] = "gen_ai_latest_experimental"
os.environ["OTEL_TRACES_SAMPLER"] = "always_on"


# Cambiar por el identificador de su equipo para distinguir las trazas.
TEAM_ID = "GRUPO_XX"
AGENT_NAME = "AgenteClima"

credential = DefaultAzureCredential()
app_insights_client = ApplicationInsightsManagementClient(
    credential=credential,
    subscription_id=SUBSCRIPTION_ID,
)
component = app_insights_client.components.get(
    resource_group_name=RESOURCE_GROUP,
    resource_name=APP_INSIGHTS_NAME,
)
connection_string = component.connection_string

# No combinar con configure_azure_monitor() en el mismo proceso.
use_microsoft_opentelemetry(
    enable_azure_monitor=True,
    azure_monitor_connection_string=connection_string,
    azure_monitor_exporter_credential=credential,
    enable_console=False,
    instrumentation_options={
        "agent_framework": {"enabled": True},
    },
)

tracer = trace.get_tracer("agent-monitoring")
```

Si ya configuraron OpenTelemetry en ese kernel, **no repitan la inicialización**: reinicien el kernel y ejecuten las celdas en orden. Conserven los clientes, los deployments y la colección ChromaDB que ya funcionan en su proyecto.

### C. Función auxiliar para tokens

Microsoft Agent Framework puede exponer el consumo de tokens en `response.usage_details`. Utilicen esta función para guardar los valores **solo cuando estén disponibles**:

```python
def registrar_tokens(span, response):
    uso = getattr(response, "usage_details", None) or {}
    if not isinstance(uso, dict):
        return

    campos = {
        "input_token_count": "gen_ai.usage.input_tokens",
        "output_token_count": "gen_ai.usage.output_tokens",
        "total_token_count": "agent.tokens.total",
    }
    for campo, atributo in campos.items():
        valor = uso.get(campo)
        if isinstance(valor, int):
            span.set_attribute(atributo, valor)
```

## 3. Ejemplo guiado: monitorear el agente de clima

Revisen cómo se agregan los spans **alrededor de operaciones que ya existen**. El agente recibe una pregunta y ejecuta una Tool que devuelve información meteorológica **ficticia**.

```text
Trace: consulta al agente de clima
└── agent.execution              ← Pregunta, respuesta, tokens y duración total
    ├── [spans automáticos]      ← Llamada(s) al modelo, si se instrumentan
    └── tool.weather_tool        ← Ciudad, resultado y duración de la Tool
```

**Código de referencia:** supone que ya ejecutaron la configuración de la sección 2. Pueden probarlo para explorar las trazas, pero **no deben entregarlo como su agente del proyecto**.

```python
# Reutilizar el cliente configurado en laboratorios anteriores.
client = OpenAIChatClient(
    model=model_llm,
    base_url=endpoint_llm,
    credential=credential,
)

@tool(name="weather_tool", description="Devuelve el clima simulado de una ciudad.")
def obtener_clima(
    ubicacion: Annotated[str, Field(description="Ciudad consultada")]
) -> str:
    inicio = time.perf_counter()

    with tracer.start_as_current_span("tool.weather_tool") as span:
        span.set_attribute("gen_ai.agent.name", AGENT_NAME)
        span.set_attribute("course.team", TEAM_ID)
        span.set_attribute("tool.name", "weather_tool")
        span.set_attribute("tool.input.ubicacion", ubicacion)

        try:
            # Simulación local: NO consulta el clima real.
            resultado = (
                f"Clima simulado en {ubicacion}: Soleado, 22 °C. "
                "Son datos ficticios."
            )
            span.set_attribute("tool.output.text", resultado)
            span.set_attribute("tool.output.length", len(resultado))
            span.set_attribute("tool.status", "success")
            return resultado

        except Exception as exc:
            span.record_exception(exc)
            span.set_status(trace.Status(trace.StatusCode.ERROR, str(exc)))
            span.set_attribute("tool.status", "error")
            raise

        finally:
            span.set_attribute(
                "tool.duration_ms", round((time.perf_counter() - inicio) * 1000, 2)
            )

agente_clima = Agent(
    client=client,
    name= AGENT_NAME,
    instructions=(
        "Eres un asistente de clima simulado. Usa weather_tool para "
        "consultar el clima y aclara que todos los datos son ficticios."
    ),
    tools=[obtener_clima],
    default_options={"store": False},
)

async def ejecutar_clima(pregunta: str):
    inicio = time.perf_counter()

    with tracer.start_as_current_span("agent.execution") as span:
        span.set_attribute("gen_ai.agent.name", AGENT_NAME)
        span.set_attribute("course.team", TEAM_ID)
        span.set_attribute("agent.name", "AgenteClima")
        span.set_attribute("agent.input.query", pregunta)

        try:
            respuesta = await agente_clima.run(
                pregunta, session=agente_clima.create_session()
            )
            span.set_attribute("agent.output.response", respuesta.text or "")
            span.set_attribute("agent.execution.status", "success")
            registrar_tokens(span, respuesta)
            return respuesta

        except Exception as exc:
            span.record_exception(exc)
            span.set_status(trace.Status(trace.StatusCode.ERROR, str(exc)))
            span.set_attribute("agent.execution.status", "error")
            raise

        finally:
            span.set_attribute(
                "agent.execution.duration_ms",
                round((time.perf_counter() - inicio) * 1000, 2),
            )

respuesta = await ejecutar_clima("¿Está soleado en Lima?")
print(respuesta.text)
```

**¿Qué observar?** Dentro de la **misma traza**, `agent.execution` permite ver la pregunta, la respuesta y la duración total; `tool.weather_tool` muestra **qué ciudad recibió, qué devolvió y cuánto tardó**. Los spans automáticos del modelo pueden mostrar el consumo de tokens. Si la Tool no fue invocada, revisen el prompt o la pregunta: un span de Tool aparece **solo cuando la función se ejecuta**.

> **Checkpoint:** comprenden cómo un span principal contiene otros spans y cómo sus atributos permiten reconstruir lo que ocurrió. **Ahora deben aplicar el mismo patrón al proyecto, no copiar el agente de clima.**

## 4. ¿Qué datos deben registrar en su agente?

Agreguen spans en los **tres componentes** que correspondan a su implementación:

| Componente | Atributos que deben observar |
| --- | --- |
| **Agente** (`agent.execution`) | Identificador/nombre, **pregunta**, **respuesta final**, modelo utilizado, **duración total**, estado (`success/error`), **tokens de entrada, salida y total** si están disponibles, y excepciones. |
| **Tool** (`tool.nombre`) | **Nombre**, **parámetros de entrada**, **resultado de salida**, tamaño de salida, **duración**, estado y excepciones. Si es una Tool que llama al RAG, también pueden registrar cuántos resultados devolvió. |
| **RAG** (`rag.retrieval`) | **Consulta de búsqueda**, colección/vector DB, filtros, `top_k`, **IDs, fuentes y contenido de los chunks recuperados**, **cantidad de chunks**, **distancias/similitud promedio**, **duración**, estado y excepciones. |

**Buenas prácticas:** registren únicamente información **100 % sintética**. Los prompts, respuestas, parámetros y chunks se enviarán como telemetría al **Application Insights compartido**. No incluyan datos personales, DNI reales, cuentas, claves ni secretos. Para evitar atributos demasiado grandes, pueden registrar una **versión recortada** del texto de cada chunk, conservando el contexto completo dentro del RAG.

## 5. Plantillas para adaptar al Proyecto Integrador

Las siguientes plantillas muestran **dónde colocar los spans y los atributos**. **No son funciones nuevas obligatorias**: agreguen la instrumentación a las funciones **que ya tienen**. Ajusten nombres de variables, llamadas y resultados a su código.

### A. RAG: trazar la recuperación en ChromaDB

Esta versión sigue el enfoque del **Laboratorio 3**: genera el embedding con Azure y consulta ChromaDB mediante `query_embeddings`. Reutilicen su `coleccion`, `cliente_embeddings` y `modelo_embedding` existentes. Si su función ya se llama `recuperar_fragmentos()`, **añadan los spans dentro de ella** en vez de duplicarla.

```python
# PLANTILLA: adaptar a su función de RAG actual.
async def recuperar_fragmentos_trazado(consulta: str, top_k: int = 3,
                                      categoria: str | None = None):
    inicio = time.perf_counter()

    with tracer.start_as_current_span("rag.retrieval") as span:
        span.set_attribute("gen_ai.agent.name", AGENT_NAME)
        span.set_attribute("course.team", TEAM_ID)
        span.set_attribute("rag.vector_db", "ChromaDB")
        span.set_attribute("rag.collection", coleccion.name)
        span.set_attribute("rag.embedding_model", modelo_embedding)
        span.set_attribute("rag.query.text", consulta)
        span.set_attribute("rag.top_k", top_k)
        if categoria is not None:
            span.set_attribute("rag.filter.category", categoria)

        try:
            if coleccion.count() == 0:
                fragmentos = []
            else:
                embedding = await cliente_embeddings.get_embeddings([consulta])
                parametros = {
                    "query_embeddings": [embedding[0].vector],
                    "n_results": min(top_k, coleccion.count()),
                    "include": ["documents", "metadatas", "distances"],
                }
                if categoria is not None:
                    parametros["where"] = {"categoria": categoria}

                datos = coleccion.query(**parametros)
                fragmentos = [
                    {"id": id_chunk, "text": texto,
                     "metadata": meta or {}, "distancia": distancia}
                    for id_chunk, texto, meta, distancia in zip(
                        datos["ids"][0], datos["documents"][0],
                        datos["metadatas"][0], datos["distances"][0]
                    )
                ]

            # Para una colección con distancia COSENO: similitud = 1 - distancia.
            similitudes = [1 - f["distancia"] for f in fragmentos]
            span.set_attribute("rag.retrieval.results_count", len(fragmentos))
            span.set_attribute("rag.chunks.ids", [f["id"] for f in fragmentos])
            span.set_attribute(
                "rag.chunks.distances", [round(f["distancia"], 4) for f in fragmentos]
            )
            span.set_attribute(
                "rag.chunks.similarities", [round(s, 4) for s in similitudes]
            )
            span.set_attribute(
                "rag.chunks.sources",
                [str(f["metadata"].get("fuente", "sin_fuente")) for f in fragmentos],
            )
            span.set_attribute(
                "rag.chunks.content",
                [f["text"][:600] for f in fragmentos],  # Solo recorte en telemetría
            )
            if similitudes:
                span.set_attribute(
                    "rag.retrieval.similarity.average",
                    round(sum(similitudes) / len(similitudes), 4),
                )
                span.set_attribute(
                    "rag.retrieval.similarity.max", round(max(similitudes), 4)
                )
            span.set_attribute("rag.retrieval.status", "success")
            return fragmentos

        except Exception as exc:
            span.record_exception(exc)
            span.set_status(trace.Status(trace.StatusCode.ERROR, str(exc)))
            span.set_attribute("rag.retrieval.status", "error")
            raise

        finally:
            span.set_attribute(
                "rag.retrieval.duration_ms",
                round((time.perf_counter() - inicio) * 1000, 2),
            )
```

**Atención:** el cálculo `1 - distancia` tiene sentido cuando la colección usa **distancia coseno**, como en el Laboratorio 3. Con otra métrica, adapten el cálculo y su interpretación; la similitud por sí sola **no garantiza** que el chunk contenga la respuesta. Si sus metadatos usan `source` en lugar de `fuente`, ajusten esa línea. **No cambien el método de embeddings ni su colección únicamente por copiar la plantilla.**

### B. Tool: trazar argumentos, resultado y RAG anidado

La plantilla de clase `buscar_conocimiento` invoca el RAG desde una Tool. **Utilícenla solo si esa es la arquitectura de su agente**. Si sus Tools realizan validaciones o consultas a JSON local, coloquen el mismo `with tracer.start_as_current_span(...)` alrededor de esa lógica (como en el ejemplo de clima).

```python
# PLANTILLA para proyectos que exponen el RAG como Tool.
@tool(name="buscar_conocimiento", description="Consulta el conocimiento sintético del RAG.")
async def buscar_conocimiento(
    consulta: Annotated[str, Field(description="Pregunta documental del usuario")]
) -> str:
    inicio = time.perf_counter()

    with tracer.start_as_current_span("tool.buscar_conocimiento") as span:
        span.set_attribute("gen_ai.agent.name", AGENT_NAME)
        span.set_attribute("course.team", TEAM_ID)
        span.set_attribute("tool.name", "buscar_conocimiento")
        span.set_attribute("tool.input.consulta", consulta)

        try:
            # Crea un span hijo: rag.retrieval.
            fragmentos = await recuperar_fragmentos_trazado(consulta, top_k=3)
            span.set_attribute("tool.output.results_count", len(fragmentos))

            if fragmentos:
                salida = "\n\n".join(
                    f"Fuente: {f['metadata'].get('fuente', 'sin_fuente')}\n"
                    f"Contenido: {f['text']}"
                    for f in fragmentos
                )
            else:
                salida = "No se encontraron documentos relevantes en la base local."

            span.set_attribute("tool.output.text", salida[:1200])
            span.set_attribute("tool.output.length", len(salida))
            span.set_attribute("tool.status", "success")
            return salida

        except Exception as exc:
            span.record_exception(exc)
            span.set_status(trace.Status(trace.StatusCode.ERROR, str(exc)))
            span.set_attribute("tool.status", "error")
            raise

        finally:
            span.set_attribute(
                "tool.duration_ms", round((time.perf_counter() - inicio) * 1000, 2)
            )
```

**Importante:** no dupliquen la recuperación. Si el RAG de su agente se ejecuta **antes** de `agent.run()`, la Tool no necesita volver a consultar ChromaDB. Cada Tool de su proyecto debe tener **su propio span**, con los argumentos y salidas correspondientes.

### C. Agente: trazar la ejecución completa

Coloquen el span principal en la función con la que realizan cada consulta al agente. **Mantengan la misma sesión** cuando necesiten probar memoria y compactación.

```python
# PLANTILLA: 'agente' y 'sesion' ya existen en su proyecto.
async def ejecutar_agente(consulta: str):
    inicio = time.perf_counter()

    with tracer.start_as_current_span("agent.execution") as span:
        span.set_attribute("gen_ai.agent.name", AGENT_NAME)
        span.set_attribute("course.team", TEAM_ID)
        span.set_attribute("gen_ai.request.model", model_llm)
        span.set_attribute("agent.input.query", consulta)

        try:
            # Conserven AQUÍ su flujo real (memoria, compactación y RAG).
            # Si recuperan RAG ANTES del agente, hagan esa llamada dentro
            # de este 'with', construyan el contexto y pásenlo a agent.run().
            # Si el RAG es una Tool, su Tool lo ejecutará cuando corresponda.
            respuesta = await agente.run(consulta, session=sesion)

            span.set_attribute("agent.output.response", (respuesta.text or "")[:1200])
            span.set_attribute("agent.output.length", len(respuesta.text or ""))
            span.set_attribute("agent.execution.status", "success")
            registrar_tokens(span, respuesta)
            return respuesta

        except Exception as exc:
            span.record_exception(exc)
            span.set_status(trace.Status(trace.StatusCode.ERROR, str(exc)))
            span.set_attribute("agent.execution.status", "error")
            raise

        finally:
            span.set_attribute(
                "agent.execution.duration_ms",
                round((time.perf_counter() - inicio) * 1000, 2),
            )
```

> **Cómo se relacionan:** si ejecutan RAG antes de `agent.run()`, normalmente verán `agent.execution → rag.retrieval` y luego los spans del modelo/Tools. Si el agente invoca `buscar_conocimiento`, podrán ver `agent.execution → tool.buscar_conocimiento → rag.retrieval`. La jerarquía exacta de los spans automáticos depende del framework y del flujo implementado.

## 6. Visualizar las trazas en Application Insights

1. Ejecuten **consultas ficticias** a su agente ya instrumentado.
2. Abran el recurso **`insightscourse`** en Azure Portal → **Application Insights**.
3. En el menú lateral izquierdo, seleccionen la opción "Investigar".
4. Seleccionen la opción "Agents" para visualizar las trazas de los agentes. Luego, en el campo "Filter by agent", ingresen el nombre de su agente. De esta manera, podrán filtrar las trazas y visualizar únicamente las correspondientes a su agente.

## 7. Pruebas obligatorias del agente del proyecto

Realicen **cuatro pruebas**, utilizando siempre información sintética:

| Prueba | Qué deben comprobar en Application Insights |
| --- | --- |
| **1. Agente** | Span principal con **pregunta, respuesta, duración, estado** y **tokens** cuando estén disponibles. |
| **2. RAG** | Span con **consulta, cantidad de chunks, IDs/fuentes, contenido recuperado, similitud promedio y latencia**. |
| **3. Tool** | Span de una **Tool propia** con parámetros de entrada, salida, latencia y estado. |
| **4. Flujo integrado** | Una misma traza donde se observe la **relación entre el agente y sus componentes** (RAG y/o Tools), sin perder memoria ni compactación. |

Para cada prueba, documenten en su notebook: **pregunta**, **respuesta obtenida**, **spans observados**, **Trace ID** y una **captura de Application Insights** donde se vean los atributos. No es necesario forzar errores reales.

**Respondan en el notebook:**

> ¿Qué parte de su agente tarda más (agente, RAG o Tools) y qué información de las trazas les ayudaría a diagnosticar una respuesta incorrecta?
