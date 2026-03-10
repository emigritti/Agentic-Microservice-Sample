"""
Self-Heal Mock API — fault injection controllata per demo di auto-correzione.

Ogni prefisso di product_id determina il comportamento dell'API:

  PROD-GOOD-*    → tutto funziona (baseline)
  PROD-FLAKY-*   → GET /catalog/products fallisce al 1° tentativo (503), poi OK
  PROD-LEGACY-*  → GET /catalog/products ritorna 404 "use legacy", ma GET /catalog/legacy funziona
  PROD-PARTIAL-* → magazzino A ritorna 503, magazzino B funziona
  PROD-INVALID-* → GET /catalog/products ritorna dati corrotti (stock=-999, price=-1)
  PROD-DOWN-*    → catalog e warehouse ritornano sempre 503

POST /admin/reset  → azzera i contatori per ripetere la demo FLAKY
"""

import asyncio
import random
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
import uvicorn

app = FastAPI(title="Self-Heal Mock API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ─── DATI CATALOGO ─────────────────────────────────────────────────────────────

CATALOG = {
    "PROD-GOOD-001": {
        "id": "PROD-GOOD-001", "name": "Laptop Business Pro 15\"",
        "category": "Laptop & Notebook", "sku": "LBP-2024-PRO",
        "price": 1249.00, "currency": "EUR",
        "supplier_id": "SUP-TECHD", "lead_time_days": 3, "active": True,
    },
    "PROD-FLAKY-002": {
        "id": "PROD-FLAKY-002", "name": "Tablet Enterprise X12",
        "category": "Tablet", "sku": "TAB-ENT-X12",
        "price": 899.00, "currency": "EUR",
        "supplier_id": "SUP-MOBILE", "lead_time_days": 5, "active": True,
    },
    "PROD-LEGACY-003": {
        "id": "PROD-LEGACY-003", "name": "NAS Storage 32TB",
        "category": "Storage", "sku": "NAS-32T-PRO",
        "price": 3199.00, "currency": "EUR",
        "supplier_id": "SUP-STORAG", "lead_time_days": 10, "active": True,
        "_legacy_note": "Migrated to legacy catalog endpoint in v2 API",
    },
    "PROD-PARTIAL-004": {
        "id": "PROD-PARTIAL-004", "name": "UPS Rack Mount 3kVA",
        "category": "Alimentazione", "sku": "UPS-3K-RACK",
        "price": 1450.00, "currency": "EUR",
        "supplier_id": "SUP-POWER", "lead_time_days": 7, "active": True,
    },
    "PROD-DOWN-006": {
        "id": "PROD-DOWN-006", "name": "Firewall Enterprise NGX",
        "category": "Security", "sku": "FW-ENT-NGX",
        "price": 8500.00, "currency": "EUR",
        "supplier_id": "SUP-SEC", "lead_time_days": 14, "active": True,
    },
}

# Dati corrotti per PROD-INVALID-005 (restituti dal catalog endpoint)
CORRUPT_DATA = {
    "PROD-INVALID-005": {
        "id": "PROD-INVALID-005", "name": "Switch PoE 48 Porte",
        "category": "Networking", "sku": None,
        "price": -1, "currency": "EUR",
        "supplier_id": None, "lead_time_days": -999, "active": None,
        "_data_quality": "CORRUPTED — fonte dati in migrazione",
    },
}

# Dati corretti nel search index (usati da /catalog/search)
SEARCH_INDEX = {
    "PROD-GOOD-001": {"id": "PROD-GOOD-001", "name": "Laptop Business Pro 15\"", "sku": "LBP-2024-PRO", "price": 1249.00, "category": "Laptop & Notebook"},
    "PROD-FLAKY-002": {"id": "PROD-FLAKY-002", "name": "Tablet Enterprise X12", "sku": "TAB-ENT-X12", "price": 899.00, "category": "Tablet"},
    "PROD-LEGACY-003": {"id": "PROD-LEGACY-003", "name": "NAS Storage 32TB", "sku": "NAS-32T-PRO", "price": 3199.00, "category": "Storage"},
    "PROD-PARTIAL-004": {"id": "PROD-PARTIAL-004", "name": "UPS Rack Mount 3kVA", "sku": "UPS-3K-RACK", "price": 1450.00, "category": "Alimentazione"},
    # PROD-INVALID-005 nel search index ha i dati corretti
    "PROD-INVALID-005": {"id": "PROD-INVALID-005", "name": "Switch PoE 48 Porte", "sku": "SW-POE-48-G", "price": 2400.00, "category": "Networking", "supplier_id": "SUP-NETW"},
    "PROD-DOWN-006": {"id": "PROD-DOWN-006", "name": "Firewall Enterprise NGX", "sku": "FW-ENT-NGX", "price": 8500.00, "category": "Security"},
}

# ─── DATI MAGAZZINO ────────────────────────────────────────────────────────────

WAREHOUSE_STOCK = {
    ("PROD-GOOD-001", "A"): 45,
    ("PROD-GOOD-001", "B"): 23,
    ("PROD-FLAKY-002", "A"): 18,
    ("PROD-FLAKY-002", "B"): 7,
    ("PROD-LEGACY-003", "A"): 8,
    ("PROD-LEGACY-003", "B"): 0,
    # PARTIAL: A è down, B funziona
    ("PROD-PARTIAL-004", "B"): 12,
    ("PROD-INVALID-005", "A"): 33,
    ("PROD-INVALID-005", "B"): 15,
    # DOWN: nessun magazzino disponibile
}

# ─── FORNITORI ─────────────────────────────────────────────────────────────────

SUPPLIERS = {
    "SUP-TECHD":  {"id": "SUP-TECHD",  "name": "TechDistrib SRL",    "city": "Milano",    "country": "IT", "rating": 4.8, "contact": "info@techdistrib.it"},
    "SUP-MOBILE": {"id": "SUP-MOBILE", "name": "MobileItalia SpA",   "city": "Roma",      "country": "IT", "rating": 4.5, "contact": "orders@mobileita.it"},
    "SUP-STORAG": {"id": "SUP-STORAG", "name": "StoragePro EU BV",   "city": "Amsterdam", "country": "NL", "rating": 4.2, "contact": "eu@storagepro.nl"},
    "SUP-POWER":  {"id": "SUP-POWER",  "name": "PowerSystems SRL",   "city": "Bologna",   "country": "IT", "rating": 4.6, "contact": "vendite@powersys.it"},
    "SUP-NETW":   {"id": "SUP-NETW",   "name": "NetworkEu BV",       "city": "Eindhoven", "country": "NL", "rating": 4.3, "contact": "sales@networkeu.nl"},
    "SUP-SEC":    {"id": "SUP-SEC",    "name": "SecureIT Partners",  "city": "Londra",    "country": "UK", "rating": 4.9, "contact": "enterprise@secureit.uk"},
}

# ─── STATO INTERNO ─────────────────────────────────────────────────────────────

# Contatore chiamate per behavior FLAKY (resettabile via /admin/reset)
_call_counts: dict[str, int] = {}


# ─── HELPER ───────────────────────────────────────────────────────────────────

def _503_catalog(detail: str = "Service temporarily unavailable"):
    return JSONResponse(
        status_code=503,
        content={
            "error": "ServiceUnavailable",
            "message": detail,
            "retry_after_seconds": 2,
        }
    )

def _503_warehouse(warehouse: str, suggestion: str | None = None):
    content = {
        "error": "WarehouseUnavailable",
        "message": f"Magazzino {warehouse} non raggiungibile al momento.",
        "warehouse": warehouse,
    }
    if suggestion:
        content["suggestion"] = suggestion
    return JSONResponse(status_code=503, content=content)


# ─── ENDPOINTS ────────────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    return {"status": "ok", "service": "selfheal-mock-api"}


# Catalog — endpoint principale (v2) ──────────────────────────────────────────

@app.get("/catalog/products/{product_id}")
async def get_catalog_product(product_id: str):
    await asyncio.sleep(random.uniform(0.05, 0.15))

    # FLAKY: fallisce al primo tentativo, poi ok
    if product_id.startswith("PROD-FLAKY-"):
        count = _call_counts.get(product_id, 0) + 1
        _call_counts[product_id] = count
        if count == 1:
            return _503_catalog(
                f"Catalog service overloaded — tentativo {count}/2. "
                "Questo è un errore transitorio, riprovare tra 2 secondi."
            )

    # LEGACY: endpoint deprecato, rimanda a quello legacy
    if product_id.startswith("PROD-LEGACY-"):
        return JSONResponse(
            status_code=404,
            content={
                "error": "EndpointDeprecated",
                "message": (
                    f"Il prodotto {product_id} è stato migrato al catalogo legacy. "
                    "Utilizzare GET /catalog/legacy/products/{product_id}"
                ),
                "use_legacy_api": True,
                "legacy_endpoint": f"/catalog/legacy/products/{product_id}",
            }
        )

    # DOWN: catalog sempre 503
    if product_id.startswith("PROD-DOWN-"):
        return _503_catalog("Catalog service is down. The operations team has been notified.")

    # INVALID: ritorna dati corrotti
    if product_id.startswith("PROD-INVALID-"):
        data = CORRUPT_DATA.get(product_id)
        if data:
            return JSONResponse(status_code=200, content=data)
        raise HTTPException(404, f"Prodotto {product_id} non trovato")

    # GOOD / PARTIAL: funziona normalmente
    product = CATALOG.get(product_id)
    if not product:
        raise HTTPException(404, f"Prodotto {product_id} non trovato nel catalogo")
    return product


# Catalog — endpoint legacy (v1 fallback) ─────────────────────────────────────

@app.get("/catalog/legacy/products/{product_id}")
async def get_catalog_product_legacy(product_id: str):
    await asyncio.sleep(random.uniform(0.1, 0.25))  # legacy è più lento

    # DOWN: anche legacy è giù
    if product_id.startswith("PROD-DOWN-"):
        return JSONResponse(
            status_code=503,
            content={
                "error": "LegacyCatalogUnavailable",
                "message": "Anche il catalog legacy è irraggiungibile. Contattare il team operations.",
            }
        )

    product = CATALOG.get(product_id)
    if not product:
        raise HTTPException(404, f"Prodotto {product_id} non trovato neanche nel catalogo legacy")

    return {**product, "_source": "legacy_catalog_v1", "_note": "Dati recuperati da sistema legacy"}


# Catalog — ricerca full-text (sempre disponibile) ───────────────────────────

@app.get("/catalog/search")
async def search_products(q: str = ""):
    await asyncio.sleep(random.uniform(0.08, 0.2))
    if not q.strip():
        return {"query": q, "results": list(SEARCH_INDEX.values()), "count": len(SEARCH_INDEX)}
    q_low = q.lower()
    results = [
        p for p in SEARCH_INDEX.values()
        if q_low in p["name"].lower()
        or q_low in (p.get("sku") or "").lower()
        or q_low in p.get("category", "").lower()
    ]
    return {"query": q, "results": results, "count": len(results)}


# Warehouse — stock check ─────────────────────────────────────────────────────

@app.get("/warehouse/{product_id}/stock")
async def get_warehouse_stock(product_id: str, warehouse: str = "A"):
    await asyncio.sleep(random.uniform(0.05, 0.15))

    # PARTIAL: magazzino A sempre giù per questo prodotto
    if product_id.startswith("PROD-PARTIAL-") and warehouse.upper() == "A":
        return _503_warehouse(
            warehouse="A",
            suggestion="Magazzino A in manutenzione programmata. Verificare magazzino B."
        )

    # DOWN: entrambi i magazzini irraggiungibili
    if product_id.startswith("PROD-DOWN-"):
        return _503_warehouse(
            warehouse=warehouse,
            suggestion="Tutti i magazzini sono irraggiungibili. Problema di rete in corso."
        )

    # FLAKY: magazzino flaky se il catalog è ancora in errore
    # (ma il flaky per warehouse lo gestiamo tramite catalog, non qui)

    stock = WAREHOUSE_STOCK.get((product_id, warehouse.upper()))
    if stock is None:
        return {"product_id": product_id, "warehouse": warehouse.upper(), "stock_quantity": 0, "note": "Prodotto non presente in questo magazzino"}

    return {
        "product_id": product_id,
        "warehouse": warehouse.upper(),
        "stock_quantity": stock,
        "unit": "pezzi",
        "last_updated": "2025-03-04T09:00:00",
    }


# Suppliers ───────────────────────────────────────────────────────────────────

@app.get("/suppliers/{supplier_id}")
async def get_supplier(supplier_id: str):
    await asyncio.sleep(random.uniform(0.05, 0.12))
    if not supplier_id or supplier_id in ("null", "None", "none"):
        return JSONResponse(
            status_code=400,
            content={"error": "InvalidSupplierId", "message": "supplier_id non valido o null"},
        )
    supplier = SUPPLIERS.get(supplier_id)
    if not supplier:
        raise HTTPException(404, f"Fornitore {supplier_id} non trovato")
    return supplier


# Service health ──────────────────────────────────────────────────────────────

@app.get("/health/services")
async def get_service_health():
    return {
        "services": {
            "catalog_v2":     {"status": "degraded",     "message": "Instabilità intermittente rilevata (503 sporadici)", "latency_avg_ms": 145},
            "catalog_legacy": {"status": "operational",  "latency_avg_ms": 280},
            "warehouse_A":    {"status": "degraded",     "message": "Manutenzione programmata su alcuni slot — ETA ripristino: 16:00", "latency_avg_ms": None},
            "warehouse_B":    {"status": "operational",  "latency_avg_ms": 38},
            "suppliers":      {"status": "operational",  "latency_avg_ms": 22},
            "search_index":   {"status": "operational",  "latency_avg_ms": 55},
        },
        "overall": "degraded",
        "affected_products": "Prodotti su magazzino A e quelli con catalog_v2 instabile",
        "incident_id": "INC-2025-0304-001",
        "timestamp": "2025-03-04T10:30:00",
        "recommended_action": (
            "Usare catalog legacy per prodotti non trovati su v2. "
            "Per stock: fare fallback su magazzino B se A non risponde."
        ),
    }


# Admin — reset contatori demo ────────────────────────────────────────────────

@app.post("/admin/reset")
async def reset_demo_state():
    """
    Azzera i contatori delle chiamate per ripetere la demo FLAKY.
    Chiamare prima di ogni nuova demo dello scenario RETRY.
    """
    count = len(_call_counts)
    _call_counts.clear()
    return {
        "message": f"Reset completato. {count} contatori azzerati.",
        "note": "I prodotti PROD-FLAKY-* torneranno a fallire al primo tentativo.",
    }


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8005, reload=True)
