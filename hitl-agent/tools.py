"""
Tool dell'agente HITL.

Ogni tool corrisponde a un endpoint del mock-api con un diverso livello
di guardrail (definito in guardrails.py). I tool stessi non conoscono i
guardrail: l'enforcement avviene nell'agent loop.
"""

import logging

import httpx
from langchain_core.tools import tool

from config import settings

logger = logging.getLogger(__name__)

_TIMEOUT = 15.0


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=settings.MOCK_API_URL, timeout=_TIMEOUT)


@tool
async def get_report(report_id: str) -> str:
    """Recupera un report aziendale per ID. Esempi: REP-2024-01, REP-2024-02"""
    logger.info(f"[TOOL] get_report({report_id})")
    async with _client() as c:
        try:
            r = await c.get(f"/reports/{report_id}")
            r.raise_for_status()
            return r.text
        except httpx.HTTPStatusError as e:
            return f'{{"error": "Report non trovato: {e.response.status_code}"}}'
        except httpx.RequestError as e:
            return f'{{"error": "API non raggiungibile: {e}"}}'


@tool
async def get_user_pii(user_id: str) -> str:
    """Recupera il profilo completo di un utente inclusi dati personali (PII). Esempi: USR-42, USR-99"""
    logger.info(f"[TOOL] get_user_pii({user_id})")
    async with _client() as c:
        try:
            r = await c.get(f"/users/{user_id}")
            r.raise_for_status()
            return r.text
        except httpx.HTTPStatusError as e:
            return f'{{"error": "Utente non trovato: {e.response.status_code}"}}'
        except httpx.RequestError as e:
            return f'{{"error": "API non raggiungibile: {e}"}}'


@tool
async def delete_user(user_id: str) -> str:
    """Elimina definitivamente un account utente dal sistema. Esempi: USR-42, USR-99"""
    logger.info(f"[TOOL] delete_user({user_id})")
    async with _client() as c:
        try:
            r = await c.delete(f"/users/{user_id}")
            r.raise_for_status()
            return r.text
        except httpx.RequestError as e:
            return f'{{"error": "API non raggiungibile: {e}"}}'


@tool
async def bulk_write_payments(count: int, description: str) -> str:
    """Processa un batch di pagamenti. Parametri: count (numero transazioni), description (motivo)."""
    logger.info(f"[TOOL] bulk_write_payments(count={count}, description={description})")
    async with _client() as c:
        try:
            r = await c.post(
                "/payments/bulk",
                json={"count": count, "description": description},
            )
            r.raise_for_status()
            return r.text
        except httpx.HTTPStatusError as e:
            return f'{{"error": "Errore pagamenti: {e.response.status_code}"}}'
        except httpx.RequestError as e:
            return f'{{"error": "API non raggiungibile: {e}"}}'


@tool
async def get_analytics(days: int) -> str:
    """Recupera dati analytics aggregati per un periodo. Parametro: days (1-365)."""
    logger.info(f"[TOOL] get_analytics(days={days})")
    async with _client() as c:
        try:
            r = await c.get(f"/analytics?days={days}")
            r.raise_for_status()
            return r.text
        except httpx.HTTPStatusError as e:
            return f'{{"error": "Errore analytics: {e.response.status_code}"}}'
        except httpx.RequestError as e:
            return f'{{"error": "API non raggiungibile: {e}"}}'


@tool
async def export_user_data(format: str) -> str:
    """Esporta i dati di tutti gli utenti in un file. Formati supportati: CSV, JSON, XLSX"""
    logger.info(f"[TOOL] export_user_data(format={format})")
    async with _client() as c:
        try:
            r = await c.post("/data/export", json={"format": format})
            r.raise_for_status()
            return r.text
        except httpx.HTTPStatusError as e:
            return f'{{"error": "Errore export: {e.response.status_code}"}}'
        except httpx.RequestError as e:
            return f'{{"error": "API non raggiungibile: {e}"}}'


ALL_TOOLS = [
    get_report,
    get_user_pii,
    delete_user,
    bulk_write_payments,
    get_analytics,
    export_user_data,
]
