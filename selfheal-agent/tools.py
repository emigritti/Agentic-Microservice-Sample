"""
Tool definitions per il Self-Healing Agent.

6 tool che coprono 3 sistemi (catalog, warehouse, suppliers).
L'agente usa questi tool e, in caso di errore, sceglie autonomamente
strategie alternative: retry, endpoint legacy, magazzino diverso, ricerca full-text.
"""

import httpx
from langchain_core.tools import tool
from config import settings
import logging

logger = logging.getLogger(__name__)


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=settings.SELFHEAL_API_URL, timeout=10.0)


# ─── CATALOG (sistema principale) ─────────────────────────────────────────────

@tool
async def lookup_product(product_id: str) -> dict:
    """
    Cerca un prodotto nel catalogo tramite l'endpoint principale (v2).
    Può restituire errori 503 (servizio temporaneamente non disponibile)
    o 404 con indicazione di usare l'endpoint legacy.
    [Sistema: Catalog v2]
    """
    logger.info(f"[TOOL] lookup_product({product_id})")
    async with _client() as c:
        try:
            r = await c.get(f"/catalog/products/{product_id}")
            if r.status_code == 200:
                return r.json()
            # Restituisce il payload dell'errore come dict per permettere all'agente di ragionare
            return r.json()
        except httpx.RequestError as e:
            return {"error": f"Catalog v2 non raggiungibile: {str(e)}"}


@tool
async def lookup_product_legacy(product_id: str) -> dict:
    """
    Cerca un prodotto nel catalogo tramite l'endpoint LEGACY (v1).
    Da usare come FALLBACK quando lookup_product ritorna errore 404
    con messaggio 'use_legacy_api' o 'EndpointDeprecated'.
    [Sistema: Catalog v1 — legacy]
    """
    logger.info(f"[TOOL] lookup_product_legacy({product_id})")
    async with _client() as c:
        try:
            r = await c.get(f"/catalog/legacy/products/{product_id}")
            if r.status_code == 200:
                return r.json()
            return r.json()
        except httpx.RequestError as e:
            return {"error": f"Catalog legacy non raggiungibile: {str(e)}"}


@tool
async def search_products(query: str) -> dict:
    """
    Ricerca full-text di prodotti nel catalogo tramite indice di ricerca.
    SEMPRE disponibile anche quando gli endpoint diretti falliscono.
    Usare come ultima risorsa quando lookup_product e lookup_product_legacy falliscono,
    o quando i dati restituiti sembrano anomali o corrotti.
    [Sistema: Search Index — sempre operativo]
    """
    logger.info(f"[TOOL] search_products('{query}')")
    async with _client() as c:
        try:
            r = await c.get("/catalog/search", params={"q": query})
            r.raise_for_status()
            return r.json()
        except httpx.RequestError as e:
            return {"error": f"Search index non raggiungibile: {str(e)}"}


# ─── WAREHOUSE ────────────────────────────────────────────────────────────────

@tool
async def check_warehouse_stock(product_id: str, warehouse: str = "A") -> dict:
    """
    Verifica la disponibilità di un prodotto in un magazzino specifico.
    Il parametro 'warehouse' accetta 'A' o 'B'.
    Se un magazzino ritorna errore 503, provare l'altro (A→B o B→A).
    [Sistema: Warehouse Management]
    """
    logger.info(f"[TOOL] check_warehouse_stock({product_id}, warehouse={warehouse})")
    async with _client() as c:
        try:
            r = await c.get(
                f"/warehouse/{product_id}/stock",
                params={"warehouse": warehouse.upper()},
            )
            if r.status_code == 200:
                return r.json()
            return r.json()
        except httpx.RequestError as e:
            return {"error": f"Warehouse {warehouse} non raggiungibile: {str(e)}"}


# ─── SUPPLIERS ────────────────────────────────────────────────────────────────

@tool
async def get_supplier_details(supplier_id: str) -> dict:
    """
    Recupera le informazioni di un fornitore dal registro fornitori.
    Usare per verificare il contatto, città e rating del fornitore associato al prodotto.
    [Sistema: Supplier Registry]
    """
    logger.info(f"[TOOL] get_supplier_details({supplier_id})")
    async with _client() as c:
        try:
            r = await c.get(f"/suppliers/{supplier_id}")
            if r.status_code == 200:
                return r.json()
            return r.json()
        except httpx.RequestError as e:
            return {"error": f"Supplier registry non raggiungibile: {str(e)}"}


# ─── SYSTEM HEALTH ────────────────────────────────────────────────────────────

@tool
async def get_service_status() -> dict:
    """
    Ottieni lo stato operativo di tutti i sistemi (catalog, warehouse, suppliers, search).
    Usare quando si incontrano errori multipli per capire quali sistemi sono degradati
    e fornire un report diagnostico all'operatore.
    [Sistema: Health Monitor]
    """
    logger.info("[TOOL] get_service_status()")
    async with _client() as c:
        try:
            r = await c.get("/health/services")
            r.raise_for_status()
            return r.json()
        except httpx.RequestError as e:
            return {"error": f"Health monitor non raggiungibile: {str(e)}"}


# ─── Export ───────────────────────────────────────────────────────────────────

ALL_TOOLS = [
    lookup_product,
    lookup_product_legacy,
    search_products,
    check_warehouse_stock,
    get_supplier_details,
    get_service_status,
]
