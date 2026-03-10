"""
Audit Agent Service — API Gateway.

Endpoints:
  GET  /health                → stato del servizio
  GET  /query/stream?q=...    → SSE streaming con extended thinking + audit trail
  GET  /scenarios             → 5 scenari predefiniti di test
  GET  /audit/log             → lista di tutte le sessioni audit
  GET  /audit/log/{session_id} → dettaglio completo sessione audit
"""

import logging
import json
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
import uvicorn

from config import settings
from agent import AuditAgent, _get_all_sessions_summary, get_session

logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="Audit Agent — Approvazione Note Spese",
    description="Agente con Extended Thinking per audit trail verificabile delle note spese aziendali",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

_agent: AuditAgent | None = None


def get_agent() -> AuditAgent:
    global _agent
    if _agent is None:
        _agent = AuditAgent()
    return _agent


# ─── Endpoints ────────────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    return {
        "status": "ok",
        "service": "audit-agent",
        "model": settings.AGENT_MODEL,
        "thinking_budget": settings.THINKING_BUDGET,
        "audit_api": settings.AUDIT_API_URL,
    }


@app.get("/query/stream")
async def stream_query(q: str):
    """
    SSE endpoint: streamma eventi dell'agente con extended thinking e audit trail.
    Emette: start, thinking, extended_thinking, reasoning, tool_start, tool_done,
            audit_entry, complete, error.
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
    """Lista degli scenari di test predefiniti."""
    return {
        "scenarios": [
            {
                "id": "SCEN-STD",
                "title": "Approvazione Standard",
                "query": (
                    "Analizza e processa la nota spese EXP-001: "
                    "€250 per una licenza software JetBrains IntelliJ IDEA presentata da Marco Bianchi."
                ),
                "decision_expected": "approved",
                "description": "Tutti i criteri soddisfatti → approvazione diretta",
                "hint": "€250 < soglia €500, ricevuta presente, budget Engineering disponibile",
                "badge": "APPROVATA",
                "badge_color": "green",
            },
            {
                "id": "SCEN-POL",
                "title": "Superamento Policy",
                "query": (
                    "Esamina la nota spese EXP-002: "
                    "€1500 per conferenza SalesForce World Tour di Laura Moretti."
                ),
                "decision_expected": "escalated",
                "description": "Importo oltre soglia policy → escalation manager",
                "hint": "€1500 > soglia conferenze €1000 → escalation obbligatoria",
                "badge": "ESCALATA",
                "badge_color": "amber",
            },
            {
                "id": "SCEN-RIC",
                "title": "Ricevuta Mancante",
                "query": (
                    "Valuta la nota spese EXP-003: "
                    "€89 per pasto di lavoro di Marco Bianchi, senza ricevuta allegata."
                ),
                "decision_expected": "integration_required",
                "description": "Ricevuta assente → richiesta integrazione documentazione",
                "hint": "Policy pasti richiede ricevuta, assente → blocco per integrazione",
                "badge": "INTEG. RICHIESTA",
                "badge_color": "blue",
            },
            {
                "id": "SCEN-BUD",
                "title": "Budget Esaurito",
                "query": (
                    "Elabora la nota spese EXP-004: "
                    "€450 per trasferta di Laura Moretti imputata al dipartimento Marketing."
                ),
                "decision_expected": "escalated",
                "description": "Budget Marketing esaurito → escalation responsabile budget",
                "hint": "Budget MKT saldo -€400 (negativo), spesa non autorizzabile",
                "badge": "ESCALATA",
                "badge_color": "amber",
            },
            {
                "id": "SCEN-CTO",
                "title": "Escalation CTO",
                "query": (
                    "Processa la nota spese EXP-005: "
                    "€3200 per MacBook Pro M3 Max di Stefano Conti per workstation AI/ML."
                ),
                "decision_expected": "escalated",
                "description": "Hardware > €1000 + importo > €3000 → escalation CTO",
                "hint": "Policy hardware: CTO richiesto per importi > €1000",
                "badge": "ESCAL. CTO",
                "badge_color": "amber",
            },
        ]
    }


@app.get("/audit/log")
async def get_audit_log():
    """Restituisce il riepilogo di tutte le sessioni audit in memoria."""
    sessions = _get_all_sessions_summary()
    return {
        "total_sessions": len(sessions),
        "sessions": sessions,
    }


@app.get("/audit/log/{session_id}")
async def get_audit_session(session_id: str):
    """Restituisce il dettaglio completo di una sessione audit."""
    session = get_session(session_id)
    if session is None:
        raise HTTPException(404, f"Sessione audit '{session_id}' non trovata")
    return session


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8008, reload=True)
