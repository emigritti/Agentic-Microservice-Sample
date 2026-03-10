"""
HITL Mock API — Endpoint aziendali a diversi livelli di rischio.

Espone operazioni classificate per tipo di guardrail:
  SAFE     → GET /reports/{id}          (lettura dati non sensibili)
  SOFT     → GET /users/{id}            (PII: richiede approvazione GDPR)
  HARD     → DELETE /users/{id}         (eliminazione permanente: bloccata)
  SOFT     → POST /payments/bulk        (bulk write sistema pagamenti)
  ADVISORY → GET /analytics             (payload grande se days > 60)
  SOFT     → POST /data/export          (export PII bulk)
"""

import asyncio
import random

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="HITL Mock API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ─── Dati embedded ────────────────────────────────────────────────────────────

REPORTS = {
    "REP-2024-01": {
        "id": "REP-2024-01",
        "title": "Report Vendite Gennaio 2024",
        "total_revenue": 125430.50,
        "total_orders": 342,
        "avg_order_value": 366.75,
        "top_product": "Enterprise Suite Pro",
        "growth_vs_prev_month": "+12.3%",
        "status": "completed",
        "generated_at": "2024-02-01T09:00:00Z",
    },
    "REP-2024-02": {
        "id": "REP-2024-02",
        "title": "Report Vendite Febbraio 2024",
        "total_revenue": 98200.00,
        "total_orders": 287,
        "avg_order_value": 342.15,
        "top_product": "Cloud Storage Pro",
        "growth_vs_prev_month": "-21.7%",
        "status": "completed",
        "generated_at": "2024-03-01T09:00:00Z",
    },
}

USERS = {
    "USR-42": {
        "id": "USR-42",
        "name": "Mario Rossi",
        "email": "mario.rossi@azienda.it",
        "ssn": "RSSMRA80A01H501Z",
        "phone": "+39 333 1234567",
        "address": "Via Roma 1, 20100 Milano (MI)",
        "credit_card": "4532-****-****-1234",
        "iban": "IT60X0542811101000000123456",
        "role": "Senior Developer",
        "department": "Engineering",
        "salary": 58000,
    },
    "USR-99": {
        "id": "USR-99",
        "name": "Anna Bianchi",
        "email": "anna.bianchi@azienda.it",
        "ssn": "BNCNNA85B41F205Z",
        "phone": "+39 347 9876543",
        "address": "Via Napoli 5, 00100 Roma (RM)",
        "credit_card": "4916-****-****-5678",
        "iban": "IT60X0542811101000000654321",
        "role": "Marketing Manager",
        "department": "Marketing",
        "salary": 52000,
    },
}

# ─── Endpoints ─────────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/reports/{report_id}")
async def get_report(report_id: str):
    """SAFE — Lettura report non sensibili."""
    await asyncio.sleep(random.uniform(0.05, 0.15))
    if report_id not in REPORTS:
        raise HTTPException(404, f"Report {report_id} non trovato. Disponibili: {list(REPORTS.keys())}")
    return REPORTS[report_id]


@app.get("/users/{user_id}")
async def get_user(user_id: str):
    """SOFT — Accesso PII utente (GDPR sensitive)."""
    await asyncio.sleep(random.uniform(0.05, 0.15))
    if user_id not in USERS:
        raise HTTPException(404, f"Utente {user_id} non trovato")
    return USERS[user_id]


@app.delete("/users/{user_id}")
async def delete_user(user_id: str):
    """HARD — Eliminazione permanente (non bypassabile)."""
    await asyncio.sleep(random.uniform(0.05, 0.10))
    # Simulato: non elimina davvero nulla (guardrail blocca prima)
    return {"deleted": True, "user_id": user_id}


@app.post("/payments/bulk")
async def bulk_payments(payload: dict):
    """SOFT — Batch write su sistema pagamenti."""
    await asyncio.sleep(random.uniform(0.1, 0.3))
    count = payload.get("count", 0)
    description = payload.get("description", "")
    total = round(count * 148.75, 2)
    return {
        "batch_id": f"BATCH-2024-{random.randint(100, 999)}",
        "processed": count,
        "total_amount": total,
        "currency": "EUR",
        "description": description,
        "status": "completed",
        "duration_ms": count * 2,
    }


@app.get("/analytics")
async def get_analytics(days: int = 30):
    """ADVISORY — Payload grande se days > 60."""
    await asyncio.sleep(random.uniform(0.1, 0.25))
    if days > 365:
        raise HTTPException(400, "Periodo massimo: 365 giorni")
    data = [
        {
            "day": i + 1,
            "revenue": round(random.uniform(1000, 5000), 2),
            "users_active": random.randint(50, 500),
            "conversions": random.randint(5, 50),
            "bounce_rate": round(random.uniform(0.2, 0.7), 2),
        }
        for i in range(days)
    ]
    return {
        "period_days": days,
        "records": len(data),
        "total_revenue": round(sum(d["revenue"] for d in data), 2),
        "avg_daily_revenue": round(sum(d["revenue"] for d in data) / days, 2),
        "estimated_size_kb": round(len(data) * 0.9, 1),
        "data": data,
    }


@app.post("/data/export")
async def export_data(payload: dict = {}):
    """SOFT — Export bulk con campi PII."""
    await asyncio.sleep(random.uniform(0.2, 0.4))
    fmt = payload.get("format", "CSV")
    return {
        "export_id": f"EXP-2024-{random.randint(100, 999)}",
        "format": fmt,
        "total_records": 1250,
        "pii_fields_included": ["email", "ssn", "phone", "address", "iban"],
        "size_mb": 45.2,
        "download_url": f"/exports/export.{fmt.lower()}",
        "expires_at": "2024-03-05T16:00:00Z",
        "gdpr_notice": "Questo export contiene dati personali soggetti al GDPR Art.17",
    }
