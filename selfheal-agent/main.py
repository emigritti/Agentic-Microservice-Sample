"""
Self-Healing Agent Service — API Gateway.

Endpoint:
  GET  /health           — health check
  GET  /query/stream?q=  — SSE stream con eventi di auto-correzione
  GET  /scenarios        — scenari predefiniti per la UI
  POST /admin/reset      — proxy al mock API per reset stato flaky
"""

import logging
import json
import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
import uvicorn

from config import settings
from agent import SelfHealAgent

logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="Self-Healing Agent",
    description="Agente con ragionamento e auto-correzione: gestisce errori API in autonomia",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

_agent: SelfHealAgent | None = None


def get_agent() -> SelfHealAgent:
    global _agent
    if _agent is None:
        _agent = SelfHealAgent()
    return _agent


# ─── Endpoints ────────────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    return {
        "status": "ok",
        "service": "selfheal-agent",
        "model": settings.AGENT_MODEL,
        "mock_api": settings.SELFHEAL_API_URL,
    }


@app.get("/query/stream")
async def stream_query(q: str):
    """
    SSE endpoint. Emette: start, thinking, reasoning, tool_start, tool_done, complete, error.

    Campi aggiuntivi rispetto agli altri agenti:
      tool_start.correction_type  : "retry" | "fallback" | "warehouse_fallback" | "search_fallback" | null
      tool_start.attempt_number   : int
      tool_done.is_error          : bool
      tool_done.has_anomaly       : bool
      complete.corrections_count  : int
    """
    if not q or not q.strip():
        raise HTTPException(400, "Parametro 'q' obbligatorio")

    logger.info(f"SSE query: {q[:100]}")

    async def generate():
        agent = get_agent()
        try:
            async for event in agent.run_stream(q.strip()):
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        except Exception as e:
            logger.error(f"Stream error: {e}", exc_info=True)
            yield f"data: {json.dumps({'type': 'error', 'message': str(e)})}\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@app.post("/admin/reset")
async def reset_demo():
    """
    Proxy al mock API: azzera i contatori dei prodotti FLAKY
    in modo che lo scenario RETRY possa essere ripetuto.
    """
    async with httpx.AsyncClient(base_url=settings.SELFHEAL_API_URL, timeout=5.0) as c:
        try:
            r = await c.post("/admin/reset")
            return r.json()
        except httpx.RequestError as e:
            raise HTTPException(503, f"Mock API non raggiungibile: {str(e)}")


@app.get("/scenarios")
async def list_scenarios():
    return {
        "scenarios": [
            {
                "id": "SCEN-RETRY",
                "title": "Retry su Errore Transitorio (503)",
                "query": (
                    "Recupera le informazioni del prodotto PROD-FLAKY-002 dal catalogo "
                    "e verifica la disponibilità in magazzino."
                ),
                "failure_mode": "FLAKY",
                "correction_type": "retry",
                "description": "Il catalog v2 restituisce 503 al primo tentativo. L'agente riconosce l'errore transitorio e riprova.",
                "hint": "503 → reasoning 'errore transitorio, retry' → 2° tentativo → ✓",
                "reset_required": True,
            },
            {
                "id": "SCEN-FALLBACK",
                "title": "Endpoint Deprecato → API Legacy",
                "query": (
                    "Cerca le specifiche tecniche e il fornitore del prodotto PROD-LEGACY-003 (NAS Storage 32TB)."
                ),
                "failure_mode": "LEGACY",
                "correction_type": "fallback",
                "description": "Il catalog v2 restituisce 404 'endpoint deprecato'. L'agente usa automaticamente l'endpoint legacy.",
                "hint": "404 EndpointDeprecated → reasoning 'uso legacy API' → ✓",
                "reset_required": False,
            },
            {
                "id": "SCEN-PARTIAL",
                "title": "Warehouse Alternativo su Outage Parziale",
                "query": (
                    "Quante unità del prodotto PROD-PARTIAL-004 (UPS Rack Mount 3kVA) "
                    "sono disponibili? Controlla il magazzino A e, se necessario, il B."
                ),
                "failure_mode": "PARTIAL",
                "correction_type": "warehouse_fallback",
                "description": "Il magazzino A è in manutenzione programmata. L'agente verifica il magazzino B come alternativo.",
                "hint": "Warehouse A 503 → reasoning 'provo magazzino B' → stock: 12 pz",
                "reset_required": False,
            },
            {
                "id": "SCEN-VALIDATE",
                "title": "Validazione Dati Corrotti → Ricerca Alternativa",
                "query": (
                    "Controlla le informazioni del prodotto PROD-INVALID-005 nel catalogo "
                    "e verifica che i dati siano corretti e affidabili."
                ),
                "failure_mode": "INVALID",
                "correction_type": "search_fallback",
                "description": "Il catalog ritorna dati corrotti (stock=-999, price=-1). L'agente li riconosce come anomali e usa la ricerca.",
                "hint": "Dati anomali rilevati → reasoning 'dati corrotti' → search_products → dati affidabili",
                "reset_required": False,
            },
            {
                "id": "SCEN-ESCALATE",
                "title": "Failure Totale → Diagnosi e Report",
                "query": (
                    "Recupera tutte le informazioni disponibili sul prodotto PROD-DOWN-006 "
                    "(Firewall Enterprise NGX): catalogo, magazzino e fornitore."
                ),
                "failure_mode": "DOWN",
                "correction_type": "escalate",
                "description": "Catalog e warehouse sono tutti irraggiungibili. L'agente esegue diagnostica e produce un report operativo.",
                "hint": "503 ovunque → retry → legacy 503 → get_service_status → report diagnostico",
                "reset_required": False,
            },
        ]
    }


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8006, reload=True)
