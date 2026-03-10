"""
Tool definitions per l'agente LangChain.
Ogni tool corrisponde a una chiamata verso il mock-api-service.
"""

import httpx
import asyncio
from typing import Optional
from langchain_core.tools import tool
from config import settings
import logging

logger = logging.getLogger(__name__)


def make_client():
    return httpx.AsyncClient(base_url=settings.MOCK_API_URL, timeout=10.0)


# ─── TOOL 1: Get customer base info ───────────────────────────────────────────

@tool
async def get_customer_info(customer_id: str) -> dict:
    """
    Recupera le informazioni anagrafiche base di un cliente.
    Restituisce: nome, email, telefono, segmento, data registrazione.
    Usare come PRIMO STEP prima di qualsiasi altra chiamata.
    """
    logger.info(f"[TOOL] get_customer_info({customer_id})")
    async with make_client() as client:
        try:
            resp = await client.get(f"/customers/{customer_id}")
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                return {"error": f"Cliente {customer_id} non trovato"}
            return {"error": f"Errore API: {e.response.status_code}"}
        except httpx.RequestError as e:
            return {"error": f"Servizio non raggiungibile: {str(e)}"}


# ─── TOOL 2: Get order history ─────────────────────────────────────────────────

@tool
async def get_order_history(customer_id: str, limit: int = 5) -> dict:
    """
    Recupera lo storico ordini di un cliente (ultimi N ordini).
    Restituisce: lista ordini con id, data, totale, status, numero articoli.
    Utile per calcolare LTV e analizzare pattern di acquisto.
    """
    logger.info(f"[TOOL] get_order_history({customer_id}, limit={limit})")
    async with make_client() as client:
        try:
            resp = await client.get(f"/customers/{customer_id}/orders", params={"limit": limit})
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPStatusError as e:
            return {"error": f"Errore ordini: {e.response.status_code}"}
        except httpx.RequestError:
            return {"error": "Servizio ordini non raggiungibile"}


# ─── TOOL 3: Get loyalty status ───────────────────────────────────────────────

@tool
async def get_loyalty_status(customer_id: str) -> dict:
    """
    Recupera lo stato del programma fedeltà del cliente.
    Restituisce: punti totali, tier (Bronze/Silver/Gold/Platinum),
    punti riscattabili, prossimo tier e punti mancanti.
    """
    logger.info(f"[TOOL] get_loyalty_status({customer_id})")
    async with make_client() as client:
        try:
            resp = await client.get(f"/customers/{customer_id}/loyalty")
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPStatusError as e:
            return {"error": f"Errore loyalty: {e.response.status_code}"}
        except httpx.RequestError:
            return {"error": "Servizio loyalty non raggiungibile"}


# ─── TOOL 4: Get support history ──────────────────────────────────────────────

@tool
async def get_support_history(customer_id: str) -> dict:
    """
    Recupera lo storico ticket di supporto del cliente.
    Restituisce: numero ticket totali/aperti, rating medio, lista ticket.
    Importante per valutare la customer satisfaction.
    """
    logger.info(f"[TOOL] get_support_history({customer_id})")
    async with make_client() as client:
        try:
            resp = await client.get(f"/customers/{customer_id}/support")
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPStatusError as e:
            return {"error": f"Errore support: {e.response.status_code}"}
        except httpx.RequestError:
            return {"error": "Servizio support non raggiungibile"}


# ─── TOOL 5: Get recommendations ─────────────────────────────────────────────

@tool
async def get_product_recommendations(customer_id: str) -> dict:
    """
    Recupera i prodotti raccomandati per il cliente basandosi sul suo segmento.
    Restituisce: lista prodotti consigliati con nome, prezzo e score di affinità.
    Usare come step FINALE per completare il profilo.
    """
    logger.info(f"[TOOL] get_product_recommendations({customer_id})")
    async with make_client() as client:
        try:
            resp = await client.get(f"/customers/{customer_id}/recommendations")
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPStatusError as e:
            return {"error": f"Errore recommendations: {e.response.status_code}"}
        except httpx.RequestError:
            return {"error": "Servizio recommendations non raggiungibile"}


# ─── TOOL 6: Parallel fetcher (batch) ────────────────────────────────────────

@tool
async def fetch_customer_data_parallel(customer_id: str) -> dict:
    """
    Esegue in PARALLELO le chiamate a ordini, loyalty e support per un cliente.
    Più efficiente di chiamarli separatamente quando servono tutti e tre i dati.
    Restituisce un dizionario con chiavi: orders, loyalty, support.
    """
    logger.info(f"[TOOL] fetch_customer_data_parallel({customer_id})")

    async def fetch_orders():
        async with make_client() as client:
            resp = await client.get(f"/customers/{customer_id}/orders")
            return resp.json() if resp.status_code == 200 else {"error": "orders failed"}

    async def fetch_loyalty():
        async with make_client() as client:
            resp = await client.get(f"/customers/{customer_id}/loyalty")
            return resp.json() if resp.status_code == 200 else {"error": "loyalty failed"}

    async def fetch_support():
        async with make_client() as client:
            resp = await client.get(f"/customers/{customer_id}/support")
            return resp.json() if resp.status_code == 200 else {"error": "support failed"}

    orders, loyalty, support = await asyncio.gather(
        fetch_orders(),
        fetch_loyalty(),
        fetch_support(),
        return_exceptions=True
    )

    return {
        "orders": orders if not isinstance(orders, Exception) else {"error": str(orders)},
        "loyalty": loyalty if not isinstance(loyalty, Exception) else {"error": str(loyalty)},
        "support": support if not isinstance(support, Exception) else {"error": str(support)},
    }


# ─── Export ───────────────────────────────────────────────────────────────────

ALL_TOOLS = [
    get_customer_info,
    fetch_customer_data_parallel,
    get_product_recommendations,
    # Tools singoli disponibili come fallback
    get_order_history,
    get_loyalty_status,
    get_support_history,
]
