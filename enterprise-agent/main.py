"""
Enterprise Agent Service — API Gateway.

Espone endpoint SSE per interagire con l'EnterpriseAgent in tempo reale
e un endpoint /scenarios per caricare gli scenari di test predefiniti.
"""

import logging
import json
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
import uvicorn

from config import settings
from agent import EnterpriseAgent

logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="Enterprise Integration Agent",
    description="Agente multi-sistema: seleziona autonomamente i tool giusti tra Inventory, HR, CRM e Finance",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

_agent: EnterpriseAgent | None = None


def get_agent() -> EnterpriseAgent:
    global _agent
    if _agent is None:
        _agent = EnterpriseAgent()
    return _agent


# ─── Endpoints ────────────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    return {
        "status": "ok",
        "service": "enterprise-agent",
        "model": settings.AGENT_MODEL,
        "enterprise_api": settings.ENTERPRISE_API_URL,
    }


@app.get("/query/stream")
async def stream_query(q: str):
    """
    SSE endpoint: streamma eventi dell'agente durante l'elaborazione della query.
    Emette: start, thinking, reasoning, tool_start, tool_done, complete, error.
    Ogni tool_start/tool_done include il campo 'system' con il nome del sistema aziendale.
    """
    if not q or not q.strip():
        raise HTTPException(400, "Parametro 'q' (query) obbligatorio")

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


@app.get("/scenarios")
async def list_scenarios():
    """Lista degli scenari di test predefiniti con metadati per la UI."""
    return {
        "scenarios": [
            {
                "id": "SCEN-A",
                "title": "Verifica Stock Ordine Cliente",
                "query": (
                    "Acme Corporation ha un ordine pending per 15 unità di PROD-001 (Laptop Pro X1). "
                    "Verifica se abbiamo stock sufficiente nel magazzino per evadere l'ordine."
                ),
                "systems": ["inventory", "crm"],
                "type": "read",
                "description": "L'agente integra Magazzino + CRM per verificare la fattibilità dell'ordine",
                "hint": "Atteso: stock=12 vs richiesti=15 → insufficiente",
            },
            {
                "id": "SCEN-B",
                "title": "Responsabile Deal e Disponibilità Team",
                "query": (
                    "Chi gestisce il deal con TechStart SRL nel CRM? "
                    "Il suo team ha disponibilità per supportare un'implementazione urgente questa settimana?"
                ),
                "systems": ["crm", "hr"],
                "type": "read",
                "description": "Query cross-sistema CRM + HR: identifica owner e capacità del team",
                "hint": "Atteso: deal owner → EMP-004 → TEAM-SALES al 85% (limited)",
            },
            {
                "id": "SCEN-C",
                "title": "Fattura Scaduta → Sollecito Automatico",
                "query": (
                    "Controlla lo stato della fattura FAT-2025-001. "
                    "Se risulta scaduta, invia immediatamente un sollecito di pagamento al cliente."
                ),
                "systems": ["finance"],
                "type": "write",
                "description": "L'agente verifica e poi agisce: read + WRITE nello stesso sistema",
                "hint": "Atteso: overdue 18 giorni → sollecito inviato via email",
            },
            {
                "id": "SCEN-D",
                "title": "Riassortimento Magazzino Critico",
                "query": (
                    "Il magazzino segnala scorte critiche su PROD-002 (Monitor UltraWide 34\"). "
                    "Verifica lo stock e crea un ordine di riassortimento da 50 pezzi se necessario."
                ),
                "systems": ["inventory"],
                "type": "write",
                "description": "Single-system: check_stock → create_reorder in sequenza condizionale",
                "hint": "Atteso: stock=3, min=15 → ordine PO creato per 50 pezzi",
            },
            {
                "id": "SCEN-E",
                "title": "Overview Multi-Sistema: Acme Corp",
                "query": (
                    "Dammi una panoramica completa su Acme Corporation: "
                    "deal attivi nel CRM, chi è il responsabile account, "
                    "e lo stato della fattura FAT-2025-001."
                ),
                "systems": ["crm", "hr", "finance"],
                "type": "read",
                "description": "Query cross-sistema CRM + HR + Finance: massima integrazione",
                "hint": "Atteso: deal €280k in negoziazione, owner Sofia Conti, fattura scaduta",
            },
        ]
    }


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8004, reload=True)
