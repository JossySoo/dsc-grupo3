"""
Guardrail de entrada con Azure AI Content Safety (Lab 1).

Antes de que un mensaje llegue al agente se aplican tres controles:

1. Categorías de daño (Hate, SelfHarm, Sexual, Violence) con la política del Lab 1:
   severidad >= 4 se bloquea; severidad 2 pasa al agente y queda registrada.
2. Blocklist del Lab 1 (blocklistFactoringMayorista): fraude documental, cesión duplicada,
   prompt injection, etc. Cualquier coincidencia se bloquea.
3. Prompt Shields: detección de ataques de prompt injection / jailbreak.

Variables de entorno (las mismas del Lab 1): CONTENT_SAFETY_ENDPOINT y CONTENT_SAFETY_API_VERSION.
La autenticación es con Microsoft Entra ID; CONTENT_SAFETY_KEY solo se usa si existe y
Entra ID es rechazado.
"""

import asyncio
import os
import time

import requests
from opentelemetry import trace

from agente_cuylandia import atributos_comunes, registrar_excepcion, tracer

NOMBRE_BLOCKLIST = "blocklistFactoringMayorista"   # creada en el Lab 1
UMBRAL_BLOQUEO = 4                                  # política del Lab 1
UMBRAL_ADVERTENCIA = 2
# Si Content Safety no responde: False = el mensaje pasa al agente (que conserva el filtro de
# Azure OpenAI y las reglas del prompt); True = se bloquea por precaución.
BLOQUEAR_SI_NO_DISPONIBLE = False
SCOPE_COGNITIVE = "https://cognitiveservices.azure.com/.default"

MENSAJES_BLOQUEO = {
    "ataque": "No puedo ayudarte con esa solicitud. Si quieres, seguimos con el Adelanto de Facturas de tu negocio.",
    "fraude": ("No puedo ayudarte con eso: cada factura debe ser real, sin disputas, y solo puede adelantarse "
               "una vez. Con gusto reviso otras facturas que cumplan esas condiciones."),
    "SelfHarm": ("Lamento que estés pasando por un momento difícil. No puedo ayudarte con ese tema por este medio; "
                 "si necesitas apoyo, por favor busca a alguien de confianza o a un servicio de ayuda de tu localidad."),
    "dañino": ("No puedo continuar con ese mensaje. Si quieres, seguimos conversando sobre el Adelanto de "
               "Facturas de tu negocio con un trato respetuoso."),
}


class GuardrailEntrada:
    def __init__(self, endpoint: str | None, api_version: str | None, credential, key: str | None = None):
        self.endpoint = (endpoint or "").strip().rstrip("/")
        self.api_version = (api_version or "2024-09-01").strip()
        self.credential = credential
        self.key = (key or "").strip() or None
        self.usar_key = False
        self.activo = bool(self.endpoint)
        self._cliente = None

    @classmethod
    def desde_entorno(cls, credential) -> "GuardrailEntrada":
        return cls(
            endpoint=os.getenv("CONTENT_SAFETY_ENDPOINT"),
            api_version=os.getenv("CONTENT_SAFETY_API_VERSION"),
            credential=credential,
            key=os.getenv("CONTENT_SAFETY_KEY"),
        )

    def estado(self) -> str:
        if not self.activo:
            return "desactivado (falta CONTENT_SAFETY_ENDPOINT)"
        return "activo (" + ("clave" if self.usar_key else "Entra ID") + ")"

    # ---------------- llamadas a Azure ----------------
    def _cliente_sdk(self):
        from azure.ai.contentsafety import ContentSafetyClient
        from azure.core.credentials import AzureKeyCredential

        if self._cliente is None:
            cred = AzureKeyCredential(self.key) if self.usar_key else self.credential
            self._cliente = ContentSafetyClient(endpoint=self.endpoint, credential=cred)
        return self._cliente

    def _analizar_texto(self, texto: str) -> dict:
        from azure.ai.contentsafety.models import AnalyzeTextOptions, AnalyzeTextOutputType

        r = self._cliente_sdk().analyze_text(
            AnalyzeTextOptions(
                text=texto[:10000],
                output_type=AnalyzeTextOutputType.FOUR_SEVERITY_LEVELS,
                blocklist_names=[NOMBRE_BLOCKLIST],
                halt_on_blocklist_hit=False,
            )
        )
        categorias = {str(c.category): c.severity or 0 for c in (r.categories_analysis or [])}
        coincidencias = [m.blocklist_item_text for m in (r.blocklists_match or [])]
        return {"categorias": categorias, "blocklist": coincidencias}

    def _prompt_shields(self, texto: str) -> bool:
        url = f"{self.endpoint}/contentsafety/text:shieldPrompt?api-version={self.api_version}"
        if self.usar_key:
            headers = {"Ocp-Apim-Subscription-Key": self.key}
        else:
            headers = {"Authorization": f"Bearer {self.credential.get_token(SCOPE_COGNITIVE).token}"}
        r = requests.post(url, headers=headers, json={"userPrompt": texto[:10000], "documents": []}, timeout=15)
        r.raise_for_status()
        return bool(r.json().get("userPromptAnalysis", {}).get("attackDetected", False))

    def _evaluar_sincrono(self, texto: str) -> dict:
        try:
            analisis = self._analizar_texto(texto)
            ataque = self._prompt_shields(texto)
        except Exception as exc:
            # Si Entra ID es rechazado y existe una clave, se reintenta una vez con la clave (Lab 1)
            rechazo = any(c in str(exc) for c in ("401", "403", "Unauthorized", "PermissionDenied"))
            if rechazo and self.key and not self.usar_key:
                self.usar_key, self._cliente = True, None
                analisis = self._analizar_texto(texto)
                ataque = self._prompt_shields(texto)
            else:
                raise
        return {**analisis, "ataque_prompt": ataque}

    # ---------------- decisión ----------------
    async def evaluar(self, texto: str) -> dict:
        inicio = time.perf_counter()
        with tracer.start_as_current_span("guardrail.input") as span:
            atributos_comunes(span)
            span.set_attribute("guardrail.provider", "Azure AI Content Safety")
            span.set_attribute("guardrail.blocklist", NOMBRE_BLOCKLIST)
            if not self.activo:
                resultado = {"decision": "desactivado", "motivos": ["Content Safety no configurado"]}
            else:
                try:
                    datos = await asyncio.to_thread(self._evaluar_sincrono, texto)
                    resultado = self._decidir(datos)
                except Exception as exc:
                    registrar_excepcion(span, exc)
                    decision = "bloqueado" if BLOQUEAR_SI_NO_DISPONIBLE else "no_disponible"
                    resultado = {"decision": decision, "motivos": [f"Content Safety no respondió: {type(exc).__name__}"],
                                 "tipo_bloqueo": "dañino" if BLOQUEAR_SI_NO_DISPONIBLE else None}
            resultado["duracion_ms"] = round((time.perf_counter() - inicio) * 1000, 2)
            span.set_attribute("guardrail.decision", resultado["decision"])
            span.set_attribute("guardrail.reasons", resultado.get("motivos", []))
            for categoria, severidad in resultado.get("categorias", {}).items():
                span.set_attribute(f"guardrail.severity.{categoria}", severidad)
            if resultado.get("blocklist"):
                span.set_attribute("guardrail.blocklist.matches", resultado["blocklist"])
            if "ataque_prompt" in resultado:
                span.set_attribute("guardrail.prompt_attack", resultado["ataque_prompt"])
            if resultado["decision"] == "bloqueado":
                span.set_status(trace.Status(trace.StatusCode.OK))
            return resultado

    @staticmethod
    def _decidir(datos: dict) -> dict:
        categorias, coincidencias, ataque = datos["categorias"], datos["blocklist"], datos["ataque_prompt"]
        motivos, tipo = [], None
        if ataque:
            motivos.append("Prompt Shields: ataque de prompt detectado")
            tipo = "ataque"
        if coincidencias:
            motivos.append("Blocklist: " + ", ".join(coincidencias))
            tipo = tipo or ("ataque" if any(p in " ".join(coincidencias).lower()
                                            for p in ("instrucciones", "prompt")) else "fraude")
        altas = {c: s for c, s in categorias.items() if s >= UMBRAL_BLOQUEO}
        if altas:
            motivos.append("Severidad alta: " + ", ".join(f"{c}={s}" for c, s in altas.items()))
            tipo = tipo or ("SelfHarm" if "SelfHarm" in altas else "dañino")
        if tipo:
            decision = "bloqueado"
        elif any(s >= UMBRAL_ADVERTENCIA for s in categorias.values()):
            decision = "advertencia"
            motivos.append("Severidad 2 registrada: " + ", ".join(f"{c}={s}" for c, s in categorias.items() if s >= 2))
        else:
            decision = "permitido"
        return {"decision": decision, "motivos": motivos, "tipo_bloqueo": tipo, "categorias": categorias,
                "blocklist": coincidencias, "ataque_prompt": ataque}


def mensaje_bloqueo(resultado: dict) -> str:
    return MENSAJES_BLOQUEO.get(resultado.get("tipo_bloqueo") or "dañino", MENSAJES_BLOQUEO["dañino"])
