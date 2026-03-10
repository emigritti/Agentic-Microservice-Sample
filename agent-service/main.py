"""
Agent Service - API Gateway
Espone endpoint per interagire con il Customer Profile Agent
"""

import logging
import time
import json
from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from typing import Optional
import uvicorn

from config import settings
from agent import CustomerProfileAgent

logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="Customer Profile Agent Service",
    description="Microservizio agente per la costruzione del profilo cliente",
    version="1.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Singleton agent
_agent: Optional[CustomerProfileAgent] = None


def get_agent() -> CustomerProfileAgent:
    global _agent
    if _agent is None:
        _agent = CustomerProfileAgent()
    return _agent


# ─── Models ──────────────────────────────────────────────────────────────────

class ProfileRequest(BaseModel):
    customer_id: str


class ProfileResponse(BaseModel):
    customer_id: str
    success: bool
    profile: Optional[dict] = None
    raw_response: Optional[str] = None
    execution_meta: dict


# ─── Endpoints ───────────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    return {
        "status": "ok",
        "service": "agent-service",
        "model": settings.AGENT_MODEL,
        "mock_api": settings.MOCK_API_URL
    }


@app.post("/profile", response_model=ProfileResponse)
async def get_customer_profile(request: ProfileRequest):
    """
    Endpoint principale: attiva l'agente per costruire il profilo completo del cliente.
    
    - Esegue tool calling multi-step
    - Sfrutta parallel execution per ridurre la latenza
    - Gestisce fallback automatici in caso di errori
    """
    logger.info(f"Profile request for customer_id={request.customer_id}")

    if not request.customer_id:
        raise HTTPException(status_code=400, detail="customer_id è obbligatorio")

    try:
        agent = get_agent()
        result = await agent.run(request.customer_id)
        return result
    except Exception as e:
        logger.error(f"Agent error for {request.customer_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Errore agente: {str(e)}")


@app.get("/profile/stream")
async def stream_customer_profile(customer_id: str):
    """
    SSE endpoint: streamma eventi dell'agente in tempo reale.
    Emette: start, thinking, tool_start, tool_done, complete, error
    """
    if not customer_id:
        raise HTTPException(status_code=400, detail="customer_id richiesto")

    logger.info(f"SSE stream request for customer_id={customer_id}")

    async def generate():
        agent = get_agent()
        try:
            async for event in agent.run_stream(customer_id):
                yield f"data: {json.dumps(event)}\n\n"
        except Exception as e:
            logger.error(f"Stream error for {customer_id}: {e}", exc_info=True)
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


@app.get("/profile/{customer_id}", response_model=ProfileResponse)
async def get_customer_profile_get(customer_id: str):
    """Shortcut GET per testare rapidamente dal browser / curl."""
    return await get_customer_profile(ProfileRequest(customer_id=customer_id))


@app.get("/customers")
async def list_test_customers():
    """Lista dei customer_id disponibili per il test."""
    return {
        "available_customers": [
            {"id": "C001", "name": "Marco Rossi", "segment": "premium"},
            {"id": "C002", "name": "Giulia Bianchi", "segment": "standard"},
            {"id": "C003", "name": "Luca Ferrari", "segment": "vip"},
            {"id": "C999", "name": "Emiliano Gritti", "segment": "standard"},
        ],
        "test_invalid": "C999"
    }


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
