"""
API local de la demo: FactoringExpert – Adelanto de Facturas, Banco de Cuylandia (ficticio).

Ejecutar desde esta carpeta:
    uvicorn app:app --port 8000
y abrir http://localhost:8000

Endpoints:
    GET  /health       estado del servicio (modelo, RAG, telemetría, guardrail)
    GET  /clientes     clientes ficticios de la campaña
    POST /sesion       inicia la llamada con un cliente (el agente saluda)
    POST /chat         envía un mensaje del cliente
    POST /aprobacion   el cliente confirma o rechaza la cita propuesta (aprobación humana)
"""

import asyncio
import json
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from agent_framework import Message

import agente_cuylandia as ac
from guardrails import GuardrailEntrada, mensaje_bloqueo

SESIONES: dict[str, dict] = {}
CANDADO_TURNO = asyncio.Lock()   # un turno a la vez: el registro de Tools es compartido
ESTADO: dict = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    ESTADO["inicio"] = await ac.inicializar()
    ESTADO["guardrail"] = GuardrailEntrada.desde_entorno(ac.credential)
    print("Servicio listo:", json.dumps(ESTADO["inicio"], ensure_ascii=False, default=str))
    yield


app = FastAPI(title="FactoringExpert – Demo Banco de Cuylandia (ficticio)", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(ac.CARPETA / "static")), name="static")


# ============================================================
# MODELOS DE ENTRADA
# ============================================================
class SesionIn(BaseModel):
    ruc: str = Field(..., description="RUC del cliente ficticio de la campaña")


class ChatIn(BaseModel):
    session_id: str
    mensaje: str = Field(..., min_length=1, max_length=2000)


class AprobacionIn(BaseModel):
    session_id: str
    aprobado: bool


# ============================================================
# UTILIDADES
# ============================================================
def obtener_sesion(session_id: str) -> dict:
    sesion = SESIONES.get(session_id)
    if sesion is None:
        raise HTTPException(404, "La sesión no existe o el servidor se reinició. Inicia una nueva llamada.")
    return sesion


def es_filtro_contenido(exc: Exception) -> bool:
    texto = f"{type(exc).__name__} {exc}".lower()
    return any(p in texto for p in ("content_filter", "content management policy", "responsibleaipolicyviolation",
                                    "jailbreak", "content filter"))


def detalle_aprobacion(solicitud) -> dict:
    argumentos = solicitud.function_call.arguments
    if isinstance(argumentos, str):
        try:
            argumentos = json.loads(argumentos)
        except json.JSONDecodeError:
            argumentos = {}
    argumentos = argumentos or {}
    canal = str(argumentos.get("canal", "videollamada"))
    return {
        "tool": solicitud.function_call.name,
        "fecha": argumentos.get("fecha"),
        "fecha_legible": ac.fecha_legible(argumentos.get("fecha", "")),
        "hora": argumentos.get("hora"),
        "canal": "teléfono" if ac.normalizar(canal) == "telefono" else canal,
    }


def fuentes_de(tools: list[dict]) -> list[dict]:
    fuentes, vistos = [], set()
    for t in tools:
        if t["tool"] != "buscar_documentacion" or t["estado"] != "ok":
            continue
        for f in t["resultado"].get("fragmentos", []):
            if f["id"] not in vistos:
                vistos.add(f["id"])
                fuentes.append({"titulo": f["titulo"], "seccion": f["seccion"], "distancia": f["distancia"]})
    return fuentes


async def procesar_turno(sesion: dict, entrada, etiqueta: str, fase: str, aplicar_guardrail: bool) -> dict:
    """Un turno completo dentro de una traza: guardrail -> agente (RAG y Tools) -> respuesta."""
    inicio = time.perf_counter()
    salida = {"tipo": "mensaje", "respuesta": "", "aprobacion": None, "guardrail": None, "tools": [],
              "fuentes": [], "tokens": None, "costo_usd": None, "error": None}

    with ac.tracer.start_as_current_span("api.turno") as raiz:
        ac.atributos_comunes(raiz)
        raiz.set_attribute("api.session_id", sesion["id"])
        raiz.set_attribute("api.cliente_ruc", sesion["cliente"]["ruc"])
        raiz.set_attribute("api.fase", fase)
        trace_id = format(raiz.get_span_context().trace_id, "032x")

        bloqueado = False
        if aplicar_guardrail:
            resultado_guardrail = await ESTADO["guardrail"].evaluar(entrada)
            salida["guardrail"] = resultado_guardrail
            if resultado_guardrail["decision"] == "bloqueado":
                bloqueado = True
                salida.update(tipo="bloqueado", respuesta=mensaje_bloqueo(resultado_guardrail))
                raiz.set_attribute("api.resultado", "bloqueado_por_guardrail")

        if not bloqueado:
            ac.REGISTRO_TOOLS.clear()
            n_compactaciones = len(ac.registro_compactacion.registros)
            try:
                respuesta, tokens, costo = await ac.ejecutar_turno(entrada, sesion["sesion"], etiqueta, sesion["id"], fase)
                salida.update(respuesta=respuesta.text or "", tokens=tokens, costo_usd=costo)
                if respuesta.user_input_requests:
                    sesion["pendiente"] = respuesta.user_input_requests[0]
                    salida.update(tipo="aprobacion", aprobacion=detalle_aprobacion(sesion["pendiente"]))
                raiz.set_attribute("api.resultado", salida["tipo"])
            except Exception as exc:
                ac.registrar_excepcion(raiz, exc)
                if es_filtro_contenido(exc):
                    salida.update(tipo="bloqueado", error="Filtro de contenido de Azure OpenAI",
                                  respuesta=("No puedo procesar ese mensaje por las políticas de seguridad del "
                                             "servicio. Si quieres, seguimos con el Adelanto de Facturas."))
                else:
                    salida.update(tipo="error", error=f"{type(exc).__name__}: {str(exc)[:300]}",
                                  respuesta="Tuve un problema técnico al procesar tu mensaje. ¿Puedes intentarlo de nuevo?")
                raiz.set_attribute("api.resultado", salida["tipo"])
            tools = list(ac.REGISTRO_TOOLS)
            salida["tools"] = [{"tool": t["tool"], "argumentos": t["argumentos"], "estado": t["estado"]} for t in tools]
            salida["fuentes"] = fuentes_de(tools)
            salida["compactacion"] = any(r["compactacion"] for r in ac.registro_compactacion.registros[n_compactaciones:])

    salida["trace_id"] = trace_id
    salida["latencia_ms"] = round((time.perf_counter() - inicio) * 1000, 1)
    salida["spans"] = ac.spans_de_traza(trace_id)

    sesion["turnos"] += 1
    if salida["costo_usd"] is not None:
        sesion["costo_usd"] = round(sesion["costo_usd"] + salida["costo_usd"], 6)
    if salida["tokens"] and isinstance(salida["tokens"].get("total"), int):
        sesion["tokens"] += salida["tokens"]["total"]
    salida["sesion"] = {"turnos": sesion["turnos"], "tokens": sesion["tokens"], "costo_usd": sesion["costo_usd"]}
    return salida


# ============================================================
# ENDPOINTS
# ============================================================
@app.get("/")
async def inicio():
    return FileResponse(ac.CARPETA / "static" / "index.html")


@app.get("/health")
async def health():
    return {
        "estado": "ok",
        **ESTADO.get("inicio", {}),
        "guardrail": ESTADO["guardrail"].estado() if "guardrail" in ESTADO else "sin inicializar",
        "sesiones_activas": len(SESIONES),
    }


@app.get("/clientes")
async def clientes():
    return [
        {"ruc": c["ruc"], "razon_social": c["razon_social"], "contacto": c["contacto"],
         "es_nuevo_factoring": c["es_nuevo_factoring"], "tea_preaprobada": c["tea_preaprobada"],
         "linea_preaprobada": c["linea_preaprobada"]}
        for c in ac.CLIENTES
    ]


@app.post("/sesion")
async def iniciar_sesion(datos: SesionIn):
    cliente = ac.buscar_cliente(datos.ruc)
    if cliente is None:
        raise HTTPException(404, "El cliente no pertenece a la campaña.")
    async with CANDADO_TURNO:
        if ac.REINICIAR_AGENDA_EN_CADA_SESION:
            ac.reiniciar_agenda()
        sesion = {"id": uuid.uuid4().hex[:12], "cliente": cliente, "sesion": ac.agente.create_session(),
                  "pendiente": None, "turnos": 0, "tokens": 0, "costo_usd": 0.0}
        SESIONES[sesion["id"]] = sesion
        contexto = ac.construir_contexto_llamada(cliente, ac.FECHA_HOY)
        salida = await procesar_turno(sesion, contexto, "[contexto de la llamada]", "saludo", aplicar_guardrail=False)
    return {"session_id": sesion["id"], "cliente": {"razon_social": cliente["razon_social"],
                                                    "contacto": cliente["contacto"]}, **salida}


@app.post("/chat")
async def chat(datos: ChatIn):
    sesion = obtener_sesion(datos.session_id)
    if sesion["pendiente"] is not None:
        raise HTTPException(409, "Primero confirma o rechaza la cita propuesta.")
    async with CANDADO_TURNO:
        return await procesar_turno(sesion, datos.mensaje, datos.mensaje, "consulta", aplicar_guardrail=True)


@app.post("/aprobacion")
async def aprobacion(datos: AprobacionIn):
    sesion = obtener_sesion(datos.session_id)
    solicitud = sesion["pendiente"]
    if solicitud is None:
        raise HTTPException(409, "No hay ninguna cita pendiente de confirmación.")
    async with CANDADO_TURNO:
        sesion["pendiente"] = None
        mensaje = Message(role="user", contents=[solicitud.to_function_approval_response(datos.aprobado)])
        etiqueta = "[aprobación del cliente: " + ("confirmada" if datos.aprobado else "rechazada") + "]"
        salida = await procesar_turno(sesion, mensaje, etiqueta, "aprobacion", aplicar_guardrail=False)
    salida["aprobado"] = datos.aprobado
    return salida
