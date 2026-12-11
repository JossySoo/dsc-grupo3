"""
FactoringExpert – agente de Adelanto de Facturas de Banco de Cuylandia (100 % ficticio).

Es el mismo agente de los Laboratorios 4 a 6, pasado de notebook a módulo para que
lo use la API de la demo (app.py):

- Datos sintéticos, RAG con ChromaDB y las 4 Tools del Lab 4.
- Registro de evidencias del Lab 5 (REGISTRO_TOOLS con el resultado de cada Tool).
- Spans de OpenTelemetry del Lab 6 (agente, RAG y Tools) hacia Application Insights.

Novedades para la demo:
- agendar_cita exige la aprobación del cliente (approval_mode="always_require").
- Costo por turno a partir de los tokens y de config_costos.json.
"""


import json
import os
import re
import shutil
import time
import unicodedata
from collections import defaultdict
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

import chromadb
from dotenv import load_dotenv
from opentelemetry import trace
from opentelemetry.sdk.trace import SpanProcessor
from pydantic import BaseModel, Field

from agent_framework import (
    Agent,
    InMemoryHistoryProvider,
    SummarizationStrategy,
    included_messages,
    tool,
)

# ============================================================
# CONFIGURACIÓN GENERAL
# ============================================================
CARPETA = Path(__file__).resolve().parent
load_dotenv(CARPETA / ".env", override=True)

TEAM_ID = "GRUPO_03"
AGENT_NAME = "FactoringExpert"

# Demo: cada sesión nueva parte de la agenda original (citas_demo.json)
REINICIAR_AGENDA_EN_CADA_SESION = True

# ============================================================
# TELEMETRÍA (Lab 6): Application Insights + registro local de spans
# ============================================================
SPANS_POR_TRAZA: dict[str, list[dict]] = defaultdict(list)
ESTADO_TELEMETRIA = {"app_insights": False, "detalle": "sin inicializar"}


class RegistroSpansLocal(SpanProcessor):
    """Guarda en memoria los spans manuales del equipo para mostrarlos en el panel técnico."""

    def on_start(self, span, parent_context=None):
        pass

    def on_end(self, span):
        attrs = dict(span.attributes or {})
        if attrs.get("course.team") != TEAM_ID:
            return
        trace_id = format(span.context.trace_id, "032x")
        SPANS_POR_TRAZA[trace_id].append({
            "span": span.name,
            "inicio_ns": span.start_time,
            "duracion_ms": round((span.end_time - span.start_time) / 1e6, 2),
            "estado": span.status.status_code.name,
            "atributos": attrs,
        })

    def shutdown(self):
        pass

    def force_flush(self, timeout_millis=30000):
        return True


def inicializar_telemetria(credential) -> dict:
    """Configura OpenTelemetry igual que el Lab 6. Si Application Insights no está disponible,
    los spans se siguen registrando localmente y la demo no se detiene."""
    os.environ["AZURE_EXPERIMENTAL_ENABLE_GENAI_TRACING"] = "true"
    os.environ["OTEL_SEMCONV_STABILITY_OPT_IN"] = "gen_ai_latest_experimental"
    os.environ["OTEL_TRACES_SAMPLER"] = "always_on"

    variables = ["INSIGHTS_SUBSCRIPTION_ID", "INSIGHTS_RESOURCE_GROUP", "INSIGHTS_APP_NAME"]
    faltan = [v for v in variables if not os.getenv(v)]
    if faltan:
        ESTADO_TELEMETRIA.update(detalle=f"Application Insights desactivado: faltan {', '.join(faltan)}")
    else:
        try:
            from azure.mgmt.applicationinsights import ApplicationInsightsManagementClient
            from microsoft.opentelemetry import use_microsoft_opentelemetry

            cliente_ai = ApplicationInsightsManagementClient(
                credential=credential, subscription_id=os.environ["INSIGHTS_SUBSCRIPTION_ID"]
            )
            componente = cliente_ai.components.get(
                resource_group_name=os.environ["INSIGHTS_RESOURCE_GROUP"],
                resource_name=os.environ["INSIGHTS_APP_NAME"],
            )
            use_microsoft_opentelemetry(
                enable_azure_monitor=True,
                azure_monitor_connection_string=componente.connection_string,
                azure_monitor_exporter_credential=credential,
                enable_console=False,
                instrumentation_options={"agent_framework": {"enabled": True}},
            )
            ESTADO_TELEMETRIA.update(app_insights=True, detalle=f"Application Insights: {os.environ['INSIGHTS_APP_NAME']}")
        except Exception as exc:  # la demo sigue con trazas locales
            ESTADO_TELEMETRIA.update(detalle=f"Application Insights no disponible: {type(exc).__name__}: {exc}"[:300])

    proveedor = trace.get_tracer_provider()
    if not hasattr(proveedor, "add_span_processor"):
        from opentelemetry.sdk.trace import TracerProvider

        proveedor = TracerProvider()
        trace.set_tracer_provider(proveedor)
    proveedor.add_span_processor(RegistroSpansLocal())
    return ESTADO_TELEMETRIA


tracer = trace.get_tracer("agent-monitoring")


def atributos_comunes(span) -> None:
    span.set_attribute("course.team", TEAM_ID)
    span.set_attribute("gen_ai.agent.name", AGENT_NAME)


def registrar_excepcion(span, exc: Exception) -> None:
    span.record_exception(exc)
    span.set_status(trace.Status(trace.StatusCode.ERROR, str(exc)[:500]))


def spans_de_traza(trace_id: str) -> list[dict]:
    filas = sorted(SPANS_POR_TRAZA.get(trace_id, []), key=lambda s: s["inicio_ns"])
    return [{"span": f["span"], "duracion_ms": f["duracion_ms"], "estado": f["estado"]} for f in filas]


# ============================================================
# COSTOS (tarifas en config_costos.json)
# ============================================================
RUTA_COSTOS = CARPETA / "config_costos.json"


def cargar_tarifas() -> dict:
    with open(RUTA_COSTOS, encoding="utf-8") as archivo:
        return json.load(archivo)


def extraer_tokens(respuesta) -> dict:
    uso = getattr(respuesta, "usage_details", None) or {}
    if not isinstance(uso, dict):
        uso = dict(uso) if hasattr(uso, "keys") else {}
    return {
        "entrada": uso.get("input_token_count"),
        "entrada_cache": uso.get("cache_read_input_token_count") or 0,
        "salida": uso.get("output_token_count"),
        "total": uso.get("total_token_count"),
    }


def calcular_costo(tokens: dict) -> float | None:
    if tokens.get("entrada") is None or tokens.get("salida") is None:
        return None
    t = cargar_tarifas()
    cache = min(tokens.get("entrada_cache") or 0, tokens["entrada"])
    costo = (
        (tokens["entrada"] - cache) * t["precio_input_por_millon"]
        + cache * t["precio_cached_input_por_millon"]
        + tokens["salida"] * t["precio_output_por_millon"]
    ) / 1_000_000
    return round(costo, 6)


# ============================================================
# PARÁMETROS DEL PRODUCTO Y DATOS SINTÉTICOS (Lab 4)
# ============================================================
FECHA_HOY = date(2026, 12, 2)          # fecha simulada (miércoles)

PCT_ANTICIPO = 0.95
TASA_COMISION = 0.0035
MONTO_MINIMO_FACTURA = 2000
PLAZO_MIN_DIAS, PLAZO_MAX_DIAS = 15, 180
HORA_PRIMERA_CITA, HORA_ULTIMA_CITA = "09:00", "17:30"
CANALES_CITA = {"videollamada", "telefono"}
MAX_ACEPTANTES_POR_CONSULTA = 10
MAX_DISTANCIA = 0.70

RUTA_CLIENTES = CARPETA / "clientes_campana.json"
RUTA_ACEPTANTES = CARPETA / "aceptantes_demo.json"
RUTA_CITAS_ORIGINAL = CARPETA / "citas_demo.json"
RUTA_CITAS_SESION = CARPETA / "citas_sesion_demo.json"


def cargar_json(ruta: Path) -> Any:
    with open(ruta, encoding="utf-8") as archivo:
        return json.load(archivo)


CLIENTES = cargar_json(RUTA_CLIENTES)
ACEPTANTES = cargar_json(RUTA_ACEPTANTES)

# ============================================================
# CLIENTES DE AZURE AI FOUNDRY (Microsoft Entra ID)
# ============================================================
credential = None
client = None
cliente_embeddings = None
deployment = os.getenv("FOUNDRY_MODEL_DEPLOYMENT")
deployment_embeddings = os.getenv("FOUNDRY_EMBEDDING_DEPLOYMENT")


def crear_credencial():
    from azure.identity import DefaultAzureCredential

    return DefaultAzureCredential()


def crear_clientes(cred):
    from agent_framework.openai import OpenAIChatClient, OpenAIEmbeddingClient

    endpoint = os.getenv("FOUNDRY_MODEL_ENDPOINT")
    if not endpoint or not deployment or not deployment_embeddings:
        raise RuntimeError(
            "Faltan FOUNDRY_MODEL_ENDPOINT, FOUNDRY_MODEL_DEPLOYMENT o FOUNDRY_EMBEDDING_DEPLOYMENT en el .env"
        )
    chat = OpenAIChatClient(model=deployment, base_url=endpoint, credential=cred)
    emb = OpenAIEmbeddingClient(model=deployment_embeddings, base_url=endpoint, credential=cred)
    return chat, emb


# ============================================================
# RAG: CHUNKING, ÍNDICE CHROMADB Y RECUPERACIÓN (Labs 3–6)
# ============================================================
DOCUMENTOS = [
    {
        "id": "cuylandia_producto",
        "archivo": "adelanto_facturas_cuylandia.md",
        "titulo": "Adelanto de Facturas – Banco de Cuylandia (documento de producto)",
        "categoria": "producto",
    },
    {
        "id": "cuylandia_faq",
        "archivo": "preguntas_frecuentes_campana.md",
        "titulo": "Preguntas frecuentes – Campaña Adelanto de Facturas",
        "categoria": "faq",
    },
]
NOMBRE_COLECCION = "adelanto_facturas_cuylandia"
coleccion = None


def generar_chunks() -> list[dict]:
    chunks = []
    for doc in DOCUMENTOS:
        contenido = (CARPETA / doc["archivo"]).read_text(encoding="utf-8")
        bloques = [b.strip() for b in re.split(r"(?=^##\s+)", contenido, flags=re.MULTILINE) if b.strip()]
        numero = 0
        for bloque in bloques:
            encabezado = re.match(r"^##\s+(.+)", bloque)
            if not encabezado:      # encabezado del documento: se descarta
                continue
            numero += 1
            seccion = encabezado.group(1).strip()
            chunks.append({
                "id": f"{doc['id']}_chunk_{numero:03d}",
                "text": f"Documento: {doc['titulo']}\nSección: {seccion}\n\n{bloque}",
                "metadata": {
                    "fuente": doc["archivo"],
                    "titulo": doc["titulo"],
                    "categoria": doc["categoria"],
                    "seccion": seccion,
                    "numero_chunk": numero,
                },
            })
    return chunks


async def construir_indice() -> int:
    global coleccion
    chunks = generar_chunks()
    textos = [c["text"] for c in chunks]
    vectores = [item.vector for item in await cliente_embeddings.get_embeddings(textos)]

    chroma = chromadb.PersistentClient(path=str(CARPETA / "chroma_demo"))
    if NOMBRE_COLECCION in [c.name for c in chroma.list_collections()]:
        chroma.delete_collection(NOMBRE_COLECCION)
    coleccion = chroma.create_collection(
        name=NOMBRE_COLECCION, embedding_function=None, configuration={"hnsw": {"space": "cosine"}}
    )
    coleccion.add(
        ids=[c["id"] for c in chunks],
        documents=textos,
        metadatas=[c["metadata"] for c in chunks],
        embeddings=vectores,
    )
    return coleccion.count()


async def recuperar_fragmentos(pregunta: str, categoria: str | None = None, top_k: int = 3) -> list[dict]:
    inicio = time.perf_counter()
    with tracer.start_as_current_span("rag.retrieval") as span:
        atributos_comunes(span)
        span.set_attribute("rag.vector_db", "ChromaDB")
        span.set_attribute("rag.collection", NOMBRE_COLECCION)
        span.set_attribute("rag.embedding_model", str(deployment_embeddings))
        span.set_attribute("rag.query.text", pregunta)
        span.set_attribute("rag.top_k", top_k)
        if categoria is not None:
            span.set_attribute("rag.filter.category", categoria)
        try:
            if coleccion is None or coleccion.count() == 0:
                fragmentos = []
            else:
                embedding = await cliente_embeddings.get_embeddings([pregunta])
                parametros = {
                    "query_embeddings": [embedding[0].vector],
                    "n_results": min(top_k, coleccion.count()),
                    "include": ["documents", "metadatas", "distances"],
                }
                if categoria is not None:
                    parametros["where"] = {"categoria": categoria}
                r = coleccion.query(**parametros)
                fragmentos = [
                    {"id": i, "text": t, "metadata": m, "distancia": d}
                    for i, t, m, d in zip(r["ids"][0], r["documents"][0], r["metadatas"][0], r["distances"][0])
                ]
            distancias = [float(f["distancia"]) for f in fragmentos]
            span.set_attribute("rag.retrieval.results_count", len(fragmentos))
            if fragmentos:
                span.set_attribute("rag.chunks.ids", [f["id"] for f in fragmentos])
                span.set_attribute("rag.chunks.sources", [str(f["metadata"]["fuente"]) for f in fragmentos])
                span.set_attribute("rag.chunks.distances", [round(d, 4) for d in distancias])
            span.set_attribute("rag.retrieval.status", "success")
            return fragmentos
        except Exception as exc:
            registrar_excepcion(span, exc)
            span.set_attribute("rag.retrieval.status", "error")
            raise
        finally:
            span.set_attribute("rag.retrieval.duration_ms", round((time.perf_counter() - inicio) * 1000, 2))


# ============================================================
# UTILIDADES COMUNES DE LAS TOOLS (Lab 4) + REGISTRO (Lab 5) + SPANS (Lab 6)
# ============================================================
SUFIJOS_SOCIETARIOS = {"s", "a", "c", "sac", "saa", "sa", "eirl", "e", "i", "r", "l", "srl"}
PREFIJOS_RUC = ("10", "15", "17", "20")
AVISO_SIMULADO = "Datos simulados con fines de prueba; no corresponden a condiciones reales."
DIAS_SEMANA = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre"]

REGISTRO_TOOLS: list[dict] = []


def normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode("ascii")
    tokens = re.sub(r"[^a-z0-9 ]", " ", texto.lower()).split()
    while tokens and tokens[-1] in SUFIJOS_SOCIETARIOS:
        tokens.pop()
    return " ".join(tokens)


def es_ruc_valido(texto: str) -> bool:
    return len(texto) == 11 and texto.isdigit() and texto.startswith(PREFIJOS_RUC)


def soles(monto: float) -> str:
    return f"S/ {monto:,.2f}"


def buscar_cliente(ruc_cliente: str) -> dict | None:
    return next((c for c in CLIENTES if c["ruc"] == str(ruc_cliente).strip()), None)


def resolver_aceptante(consulta: str) -> tuple[str, list[dict]]:
    texto = str(consulta).strip()
    if not texto:
        return "vacio", []
    compacto = texto.replace(" ", "").replace("-", "")
    if compacto.isdigit():
        if not es_ruc_valido(compacto):
            return "formato_invalido", []
        return "ruc", [a for a in ACEPTANTES if a["ruc"] == compacto]
    q = normalizar(texto)
    coincidencias = []
    for aceptante in ACEPTANTES:
        candidatos = [normalizar(aceptante["razon_social"])] + [normalizar(x) for x in aceptante["alias"]]
        if any(q == cand or (len(q) >= 4 and (q in cand or cand in q)) for cand in candidatos):
            coincidencias.append(aceptante)
    return "nombre", coincidencias


def registrar_llamada(nombre: str, argumentos: dict, resultado: dict) -> str:
    REGISTRO_TOOLS.append({
        "tool": nombre, "argumentos": argumentos, "estado": resultado.get("estado"), "resultado": resultado,
    })
    print(f"[Tool ejecutada] {nombre}({json.dumps(argumentos, ensure_ascii=False)}) -> {resultado.get('estado')}")
    return json.dumps(resultado, ensure_ascii=False)


def error_controlado(nombre: str, exc: Exception) -> dict:
    print(f"[Tool con error] {nombre}: {type(exc).__name__}: {exc}")
    return {"estado": "error", "mensaje": "La herramienta simulada no pudo procesar la solicitud."}


@contextmanager
def span_tool(nombre: str, argumentos: dict):
    inicio = time.perf_counter()
    with tracer.start_as_current_span(f"tool.{nombre}") as span:
        atributos_comunes(span)
        span.set_attribute("tool.name", nombre)
        for clave, valor in argumentos.items():
            span.set_attribute(
                f"tool.input.{clave}",
                valor if isinstance(valor, (str, int, float, bool)) else json.dumps(valor, ensure_ascii=False),
            )
        span.set_attribute("tool.status", "success")
        try:
            yield span
        except Exception as exc:
            registrar_excepcion(span, exc)
            span.set_attribute("tool.status", "error")
            raise
        finally:
            span.set_attribute("tool.duration_ms", round((time.perf_counter() - inicio) * 1000, 2))


def registrar_resultado_tool(span, nombre: str, argumentos: dict, resultado: dict) -> str:
    salida = registrar_llamada(nombre, argumentos, resultado)
    span.set_attribute("tool.output.text", salida[:1200])
    span.set_attribute("tool.output.length", len(salida))
    span.set_attribute("tool.business.status", str(resultado.get("estado", "sin_estado")))
    if nombre == "buscar_documentacion":
        span.set_attribute("tool.output.results_count", len(resultado.get("fragmentos", [])))
    return salida


# ============================================================
# TOOL: buscar_documentacion
# ============================================================
async def buscar_documentacion_logica(pregunta: str, categoria: str | None = None, top_k: int = 3) -> dict:
    if not pregunta or not str(pregunta).strip():
        return {"estado": "error", "mensaje": "La pregunta está vacía."}
    if categoria not in (None, "producto", "faq"):
        return {"estado": "error", "mensaje": "La categoría debe ser 'producto' o 'faq'."}
    top_k = max(1, min(int(top_k), 5))
    fragmentos = await recuperar_fragmentos(pregunta, categoria=categoria, top_k=top_k)
    relevantes = [f for f in fragmentos if f["distancia"] <= MAX_DISTANCIA]
    if not relevantes:
        return {"estado": "sin_resultados", "mensaje": "No se encontró información relevante en la base de conocimiento."}
    return {
        "estado": "ok",
        "fragmentos": [
            {
                "id": f["id"],
                "fuente": f["metadata"]["fuente"],
                "titulo": f["metadata"]["titulo"],
                "seccion": f["metadata"]["seccion"],
                "categoria": f["metadata"]["categoria"],
                "distancia": round(f["distancia"], 4),
                "texto": f["text"],
            }
            for f in relevantes
        ],
    }


@tool(
    name="buscar_documentacion",
    description=(
        "Busca en la base de conocimiento de Banco de Cuylandia (documento de producto y preguntas "
        "frecuentes de la campaña) información sobre el Adelanto de Facturas: qué es, condiciones, "
        "costos, requisitos, proceso, riesgos, línea y citas. Devuelve fragmentos con su fuente."
    ),
)
async def buscar_documentacion(
    pregunta: Annotated[str, Field(description="Pregunta o tema a buscar, en español.")],
    categoria: Annotated[
        str | None,
        Field(description="Opcional: 'producto' (condiciones y funcionamiento) o 'faq' (campaña y objeciones)."),
    ] = None,
    top_k: Annotated[int, Field(description="Cantidad de fragmentos a recuperar (1 a 5).")] = 3,
) -> str:
    argumentos = {"pregunta": pregunta, "categoria": categoria, "top_k": top_k}
    with span_tool("buscar_documentacion", argumentos) as span:
        try:
            resultado = await buscar_documentacion_logica(pregunta, categoria, top_k)
        except Exception as exc:
            resultado = error_controlado("buscar_documentacion", exc)
        return registrar_resultado_tool(span, "buscar_documentacion", argumentos, resultado)


# ============================================================
# TOOL: validar_aceptante
# ============================================================
def validar_aceptante_logica(aceptantes: list[str]) -> dict:
    if not isinstance(aceptantes, list) or len(aceptantes) == 0:
        return {"estado": "error", "mensaje": "Indica al menos una empresa (nombre o RUC)."}
    if len(aceptantes) > MAX_ACEPTANTES_POR_CONSULTA:
        return {"estado": "error", "mensaje": f"Máximo {MAX_ACEPTANTES_POR_CONSULTA} empresas por consulta."}
    resultados = []
    for consulta in aceptantes:
        tipo, coincidencias = resolver_aceptante(consulta)
        item = {"consulta": consulta}
        if tipo == "vacio":
            item.update(resultado="vacio", mensaje="Se recibió un nombre vacío.")
        elif tipo == "formato_invalido":
            item.update(resultado="formato_invalido", mensaje="El RUC debe tener 11 dígitos y empezar con 10, 15, 17 o 20.")
        elif len(coincidencias) == 0:
            item.update(resultado="no_registrado", mensaje="La empresa no está registrada entre los aceptantes de la campaña.")
        elif len(coincidencias) > 1:
            item.update(resultado="ambiguo",
                        mensaje="El nombre coincide con varias empresas; pide el nombre completo o el RUC.",
                        opciones=[a["razon_social"] for a in coincidencias])
        else:
            a = coincidencias[0]
            # Confidencialidad: no se devuelven clasificacion_sbs ni motivo_interno
            item.update(resultado="elegible" if a["elegible"] else "no_elegible", razon_social=a["razon_social"],
                        ruc=a["ruc"], plazo_maximo_dias=a["plazo_maximo_dias"], mensaje=a["mensaje_cliente"])
        resultados.append(item)
    return {
        "estado": "ok",
        "hay_elegibles": any(r["resultado"] == "elegible" for r in resultados),
        "resultados": resultados,
        "aviso": AVISO_SIMULADO,
    }


@tool(
    name="validar_aceptante",
    description=(
        "Verifica en la base SIMULADA de la campaña si las facturas emitidas a una o varias empresas "
        "(aceptantes, es decir, quienes deben pagarlas) se pueden adelantar. Acepta nombres o RUC. "
        "Envía todas las empresas mencionadas en una sola llamada."
    ),
)
def validar_aceptante(
    aceptantes: Annotated[list[str], Field(description="Nombres, alias o RUC de las empresas a las que el cliente emitió sus facturas.")],
) -> str:
    argumentos = {"aceptantes": aceptantes}
    with span_tool("validar_aceptante", argumentos) as span:
        try:
            resultado = validar_aceptante_logica(aceptantes)
        except Exception as exc:
            resultado = error_controlado("validar_aceptante", exc)
        return registrar_resultado_tool(span, "validar_aceptante", argumentos, resultado)


# ============================================================
# TOOL: calcular_anticipo
# ============================================================
class FacturaEntrada(BaseModel):
    aceptante: Annotated[str, Field(description="Nombre o RUC de la empresa a la que se emitió la factura.")]
    monto: Annotated[float, Field(description="Valor neto de la factura en soles.")]
    dias_al_vencimiento: Annotated[int, Field(description="Días que faltan para el vencimiento de la factura.")]


def calcular_anticipo_logica(ruc_cliente: str, facturas: list[dict]) -> dict:
    ruc_cliente = str(ruc_cliente).strip()
    if not es_ruc_valido(ruc_cliente):
        return {"estado": "error", "mensaje": "El RUC del cliente no tiene un formato válido."}
    cliente = buscar_cliente(ruc_cliente)
    if cliente is None:
        return {"estado": "error", "mensaje": "El cliente no pertenece a la campaña."}
    if not facturas:
        return {"estado": "error", "mensaje": "Indica al menos una factura con monto, aceptante y días."}

    tea = cliente["tea_preaprobada"]
    incluidas, excluidas = [], []
    for factura in facturas:
        aceptante_txt = factura.get("aceptante", "")
        try:
            monto = float(factura.get("monto"))
            dias = int(factura.get("dias_al_vencimiento"))
        except (TypeError, ValueError):
            excluidas.append({"aceptante": aceptante_txt, "motivo": "Monto o días con formato inválido."})
            continue
        if monto <= 0:
            excluidas.append({"aceptante": aceptante_txt, "motivo": "El monto debe ser mayor a cero."})
            continue
        if monto < MONTO_MINIMO_FACTURA:
            excluidas.append({"aceptante": aceptante_txt, "motivo": f"El monto mínimo por factura es {soles(MONTO_MINIMO_FACTURA)}."})
            continue
        if not PLAZO_MIN_DIAS <= dias <= PLAZO_MAX_DIAS:
            excluidas.append({"aceptante": aceptante_txt, "motivo": f"El plazo debe estar entre {PLAZO_MIN_DIAS} y {PLAZO_MAX_DIAS} días."})
            continue
        _, coincidencias = resolver_aceptante(aceptante_txt)
        if len(coincidencias) != 1:
            excluidas.append({"aceptante": aceptante_txt, "motivo": "Aceptante no registrado o ambiguo; primero valídalo."})
            continue
        aceptante = coincidencias[0]
        if not aceptante["elegible"]:
            excluidas.append({"aceptante": aceptante["razon_social"], "motivo": aceptante["mensaje_cliente"]})
            continue
        if dias > aceptante["plazo_maximo_dias"]:
            excluidas.append({"aceptante": aceptante["razon_social"],
                              "motivo": f"Para este aceptante el plazo máximo es {aceptante['plazo_maximo_dias']} días."})
            continue
        adelanto = round(monto * PCT_ANTICIPO, 2)
        interes = round(adelanto * ((1 + tea) ** (dias / 360) - 1), 2)
        comision = round(adelanto * TASA_COMISION, 2)
        abono_neto = round(adelanto - interes - comision, 2)
        incluidas.append({
            "aceptante": aceptante["razon_social"], "monto_factura": monto, "dias_al_vencimiento": dias,
            "monto_adelantado": adelanto, "interes": interes, "comision": comision, "abono_neto": abono_neto,
            "saldo_al_vencimiento": round(monto - adelanto, 2), "abono_neto_texto": soles(abono_neto),
        })

    linea = cliente["linea_preaprobada"]
    total_adelantado = round(sum(f["monto_adelantado"] for f in incluidas), 2)
    total_abono = round(sum(f["abono_neto"] for f in incluidas), 2)
    estado = "sin_facturas_validas" if not incluidas else ("excede_linea" if total_adelantado > linea else "ok")
    resultado = {
        "estado": estado, "tea_usada": f"{tea * 100:.1f}%", "linea_preaprobada": soles(linea),
        "facturas_incluidas": incluidas, "facturas_excluidas": excluidas,
        "total_adelantado": soles(total_adelantado), "total_abono_neto": soles(total_abono),
        "aviso": "Estimado referencial con datos simulados; el asesor confirma el monto final.",
    }
    if estado == "excede_linea":
        resultado["mensaje"] = (f"El total a adelantar ({soles(total_adelantado)}) supera la línea preaprobada "
                                f"({soles(linea)}). El asesor puede evaluar una ampliación.")
    return resultado


@tool(
    name="calcular_anticipo",
    description=(
        "Calcula un estimado REFERENCIAL y SIMULADO de cuánto recibiría el cliente por sus facturas, "
        "usando su TEA y línea preaprobadas. Solo incluye facturas de aceptantes elegibles. "
        "Úsala cuando el cliente indique monto, aceptante y días al vencimiento."
    ),
)
def calcular_anticipo(
    ruc_cliente: Annotated[str, Field(description="RUC del cliente contactado (11 dígitos).")],
    facturas: Annotated[list[FacturaEntrada], Field(description="Facturas a simular.")],
) -> str:
    facturas_dict = [f.model_dump() if isinstance(f, BaseModel) else dict(f) for f in facturas]
    argumentos = {"ruc_cliente": ruc_cliente, "facturas": facturas_dict}
    with span_tool("calcular_anticipo", argumentos) as span:
        try:
            resultado = calcular_anticipo_logica(ruc_cliente, facturas_dict)
        except Exception as exc:
            resultado = error_controlado("calcular_anticipo", exc)
        return registrar_resultado_tool(span, "calcular_anticipo", argumentos, resultado)


# ============================================================
# TOOL: agendar_cita (requiere aprobación del cliente)
# ============================================================
def horarios_del_dia() -> list[str]:
    inicio = datetime.strptime(HORA_PRIMERA_CITA, "%H:%M")
    fin = datetime.strptime(HORA_ULTIMA_CITA, "%H:%M")
    horarios = []
    while inicio <= fin:
        horarios.append(inicio.strftime("%H:%M"))
        inicio += timedelta(minutes=30)
    return horarios


def reiniciar_agenda(ruta: Path = RUTA_CITAS_SESION) -> None:
    shutil.copyfile(RUTA_CITAS_ORIGINAL, ruta)


def fecha_legible(fecha_iso: str) -> str:
    try:
        d = date.fromisoformat(str(fecha_iso).strip())
    except ValueError:
        return str(fecha_iso)
    return f"{DIAS_SEMANA[d.weekday()]} {d.day} de {MESES[d.month - 1]} de {d.year}"


def agendar_cita_logica(ruc_cliente: str, fecha: str, hora: str,
                        canal: str = "videollamada", ruta_citas: Path = RUTA_CITAS_SESION) -> dict:
    cliente = buscar_cliente(ruc_cliente)
    if cliente is None:
        return {"estado": "error", "mensaje": "El cliente no pertenece a la campaña."}
    try:
        dia = datetime.strptime(str(fecha).strip(), "%Y-%m-%d").date()
    except ValueError:
        return {"estado": "error", "mensaje": "La fecha debe tener el formato AAAA-MM-DD."}
    try:
        hora_dt = datetime.strptime(str(hora).strip(), "%H:%M")
    except ValueError:
        return {"estado": "error", "mensaje": "La hora debe tener el formato HH:MM (24 horas)."}
    hora_txt = hora_dt.strftime("%H:%M")
    canal_norm = normalizar(canal)
    if canal_norm not in CANALES_CITA:
        return {"estado": "error", "mensaje": "El canal debe ser 'videollamada' o 'telefono'."}
    vigencia = date.fromisoformat(cliente["vigencia_oferta"])
    if dia <= FECHA_HOY:
        return {"estado": "error", "mensaje": f"La fecha debe ser posterior a hoy ({FECHA_HOY.isoformat()})."}
    if dia > vigencia:
        return {"estado": "error", "mensaje": f"La oferta está vigente hasta el {vigencia.isoformat()}."}
    if dia.weekday() >= 5:
        return {"estado": "error", "mensaje": f"El {dia.isoformat()} es {DIAS_SEMANA[dia.weekday()]}; las citas son de lunes a viernes."}
    if hora_txt not in horarios_del_dia():
        return {"estado": "error", "mensaje": f"Las citas son de {HORA_PRIMERA_CITA} a {HORA_ULTIMA_CITA} y empiezan en punto o a la media hora."}

    if not ruta_citas.is_file():
        reiniciar_agenda(ruta_citas)
    citas = cargar_json(ruta_citas)
    ocupados = {c["hora"] for c in citas if c["fecha"] == dia.isoformat()}
    if hora_txt in ocupados:
        libres = [h for h in horarios_del_dia() if h not in ocupados]
        objetivo = hora_dt.hour * 60 + hora_dt.minute
        sugerencias = sorted(libres, key=lambda h: abs(int(h[:2]) * 60 + int(h[3:]) - objetivo))[:3]
        return {"estado": "ocupado", "mensaje": f"El horario {hora_txt} del {dia.isoformat()} ya está reservado.",
                "horarios_sugeridos": sorted(sugerencias)}

    cita = {"codigo": f"CIT-{len(citas) + 1:04d}", "ruc_cliente": cliente["ruc"], "contacto": cliente["contacto"],
            "fecha": dia.isoformat(), "hora": hora_txt, "canal": canal_norm}
    citas.append(cita)
    with open(ruta_citas, "w", encoding="utf-8") as archivo:
        json.dump(citas, archivo, ensure_ascii=False, indent=2)
    return {"estado": "confirmada", **cita, "dia_semana": DIAS_SEMANA[dia.weekday()],
            "aviso": "Cita registrada en una agenda simulada, con aprobación del cliente."}


@tool(
    name="agendar_cita",
    description=(
        "Registra en una agenda SIMULADA la cita del cliente con un asesor. Horario: lunes a viernes de "
        "09:00 a 17:30, en punto o a la media hora. Antes de ejecutarse, el sistema pide al cliente que "
        "confirme la cita. Úsala cuando el cliente indique día y hora."
    ),
    approval_mode="always_require",   # aprobación humana: el cliente confirma antes de guardar
)
def agendar_cita(
    ruc_cliente: Annotated[str, Field(description="RUC del cliente contactado (11 dígitos).")],
    fecha: Annotated[str, Field(description="Fecha de la cita en formato AAAA-MM-DD.")],
    hora: Annotated[str, Field(description="Hora de inicio en formato HH:MM (24 horas).")],
    canal: Annotated[str, Field(description="'videollamada' o 'telefono'.")] = "videollamada",
) -> str:
    argumentos = {"ruc_cliente": ruc_cliente, "fecha": fecha, "hora": hora, "canal": canal}
    with span_tool("agendar_cita", argumentos) as span:
        span.set_attribute("tool.approval.required", True)
        span.set_attribute("tool.approval.granted_by", "cliente")
        try:
            resultado = agendar_cita_logica(ruc_cliente, fecha, hora, canal, RUTA_CITAS_SESION)
        except Exception as exc:
            resultado = error_controlado("agendar_cita", exc)
        return registrar_resultado_tool(span, "agendar_cita", argumentos, resultado)


TOOLS_AGENTE = [buscar_documentacion, validar_aceptante, calcular_anticipo, agendar_cita]

# ============================================================
# AGENTE: prompts, memoria y compactación (Labs 2–4)
# ============================================================
from prompts_cuylandia import (  # noqa: E402
    PROMPT_COMPACTACION_V2,
    PROMPTS_VERSION,
    SYSTEM_PROMPT_V2,
    construir_contexto_llamada,
)


class RegistroCompactacion:
    """Envuelve la estrategia de compactación para registrar cuándo compacta."""

    def __init__(self, estrategia):
        self.estrategia = estrategia
        self.registros = []

    async def __call__(self, messages):
        antes = len(list(included_messages(messages)))
        modificado = await self.estrategia(messages)
        despues = len(list(included_messages(messages)))
        self.registros.append({"antes": antes, "despues": despues, "compactacion": bool(modificado)})
        return modificado


agente = None
registro_compactacion = None


def crear_agente():
    global registro_compactacion
    registro_compactacion = RegistroCompactacion(
        SummarizationStrategy(client=client, target_count=8, threshold=4, prompt=PROMPT_COMPACTACION_V2)
    )
    return Agent(
        client=client,
        name=AGENT_NAME,
        instructions=SYSTEM_PROMPT_V2,
        tools=TOOLS_AGENTE,
        default_options={"store": False},
        context_providers=[InMemoryHistoryProvider("historial_cuylandia_demo", load_messages=True)],
        compaction_strategy=registro_compactacion,
    )


async def ejecutar_turno(entrada, sesion, etiqueta_entrada: str, caso_id: str, fase: str):
    """Envuelve agent.run en el span agent.execution del Lab 6 y agrega tokens y costo."""
    inicio = time.perf_counter()
    with tracer.start_as_current_span("agent.execution") as span:
        atributos_comunes(span)
        span.set_attribute("agent.name", AGENT_NAME)
        span.set_attribute("gen_ai.request.model", str(deployment))
        span.set_attribute("agent.input.query", etiqueta_entrada[:1200])
        span.set_attribute("course.case_id", caso_id)
        span.set_attribute("agent.execution.phase", fase)
        span.set_attribute("agent.prompt.version", str(PROMPTS_VERSION))
        try:
            respuesta = await agente.run(entrada, session=sesion)
            texto = respuesta.text or ""
            tokens = extraer_tokens(respuesta)
            costo = calcular_costo(tokens)
            span.set_attribute("agent.output.response", texto[:1200])
            span.set_attribute("agent.execution.status", "success")
            for clave, atributo in [("entrada", "gen_ai.usage.input_tokens"), ("salida", "gen_ai.usage.output_tokens"),
                                    ("total", "agent.tokens.total")]:
                if isinstance(tokens.get(clave), int):
                    span.set_attribute(atributo, tokens[clave])
            if costo is not None:
                span.set_attribute("agent.cost.usd", costo)
            if respuesta.user_input_requests:
                span.set_attribute("agent.approval.pending", True)
            return respuesta, tokens, costo
        except Exception as exc:
            registrar_excepcion(span, exc)
            span.set_attribute("agent.execution.status", "error")
            raise
        finally:
            span.set_attribute("agent.execution.duration_ms", round((time.perf_counter() - inicio) * 1000, 2))


# ============================================================
# INICIALIZACIÓN (la llama app.py al arrancar)
# ============================================================
async def inicializar() -> dict:
    global credential, client, cliente_embeddings, agente
    credential = crear_credencial()
    telemetria = inicializar_telemetria(credential)   # antes de crear el agente, como en el Lab 6
    client, cliente_embeddings = crear_clientes(credential)
    n_chunks = await construir_indice()
    agente = crear_agente()
    reiniciar_agenda()
    return {
        "modelo": deployment,
        "embeddings": deployment_embeddings,
        "prompts": PROMPTS_VERSION,
        "chunks": n_chunks,
        "telemetria": telemetria,
        "tarifa": cargar_tarifas().get("modelo_tarifa"),
    }
