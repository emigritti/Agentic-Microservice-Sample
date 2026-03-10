"""
Refund Agent Service - API Gateway
Espone endpoint per interagire con il Refund Agent (Task Decomposition demo).
"""

import json
import logging
from typing import Optional

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from agent import RefundAgent
from config import settings

logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="Refund Agent Service",
    description="Agente autonomo per rimborsi ordini con Task Decomposition",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

_agent: Optional[RefundAgent] = None


def get_agent() -> RefundAgent:
    global _agent
    if _agent is None:
        _agent = RefundAgent()
    return _agent


# ─── Models ──────────────────────────────────────────────────────────────────

class RefundRequest(BaseModel):
    order_id: str


# ─── Endpoints ───────────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    return {
        "status": "ok",
        "service": "refund-agent",
        "model": settings.AGENT_MODEL,
    }


@app.get("/orders")
async def list_test_orders():
    """Lista degli ordini di test con descrizione dello scenario."""
    return {
        "scenarios": [
            {
                "order_id": "ORD-REFUND-OK",
                "label": "Happy Flow",
                "type": "success",
                "description": "Consegnato 6 giorni fa · Reso gratuito (0% penale)",
                "customer": "Marco Rossi",
                "product": "Smartwatch Pro X",
                "amount": 299.00,
                "expected": "Rimborso integrale: €299.00",
            },
            {
                "order_id": "ORD-REFUND-PENALTY",
                "label": "Penale 25%",
                "type": "warning",
                "description": "Consegnato 82 giorni fa · Penale 25% applicata",
                "customer": "Luca Ferrari",
                "product": "Laptop Gaming 4K",
                "amount": 1899.00,
                "expected": "Rimborso parziale: €1424.25 (−€474.75)",
            },
            {
                "order_id": "ORD-REFUND-PROC",
                "label": "In Lavorazione",
                "type": "error",
                "description": "Ordine ancora in processing · Rimborso non applicabile",
                "customer": "Giulia Bianchi",
                "product": "Cuffie Bluetooth",
                "amount": 59.99,
                "expected": "Stop: ordine non consegnato",
            },
            {
                "order_id": "ORD-REFUND-GHOST",
                "label": "Non Trovato",
                "type": "error",
                "description": "Ordine inesistente nel sistema",
                "customer": "—",
                "product": "—",
                "amount": None,
                "expected": "Stop: ordine non trovato",
            },
            {
                "order_id": "ORD-REFUND-FAIL",
                "label": "Payment Failure",
                "type": "error",
                "description": "Gateway di pagamento non disponibile",
                "customer": "Marco Rossi",
                "product": "Auricolari Wireless Elite",
                "amount": 189.00,
                "expected": "Errore: gateway timeout al 3° step",
            },
        ]
    }


@app.post("/refund")
async def process_refund(request: RefundRequest):
    """Endpoint principale: attiva l'agente per elaborare il rimborso."""
    if not request.order_id:
        raise HTTPException(status_code=400, detail="order_id è obbligatorio")
    logger.info(f"Refund request: order_id={request.order_id}")
    try:
        agent = get_agent()
        return await agent.run(request.order_id)
    except Exception as e:
        logger.error(f"Agent error for {request.order_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Errore agente: {str(e)}")


@app.get("/refund/stream")
async def stream_refund(order_id: str):
    """
    SSE endpoint: streamma gli eventi dell'agente in tempo reale.
    Tipi: start, thinking, reasoning, tool_start, tool_done, complete, error
    """
    if not order_id:
        raise HTTPException(status_code=400, detail="order_id richiesto")
    logger.info(f"SSE stream: order_id={order_id}")

    async def generate():
        agent = get_agent()
        try:
            async for event in agent.run_stream(order_id):
                yield f"data: {json.dumps(event)}\n\n"
        except Exception as e:
            logger.error(f"Stream error for {order_id}: {e}", exc_info=True)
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


@app.get("/refund/{order_id}")
async def process_refund_get(order_id: str):
    """Shortcut GET per test rapido da browser/curl."""
    return await process_refund(RefundRequest(order_id=order_id))


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8002, reload=True)
