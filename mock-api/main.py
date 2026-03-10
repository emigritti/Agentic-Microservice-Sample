"""
Mock API Service - simula microservizi esterni
Espone endpoint REST che l'agente chiamerà come tool calls
"""

import random
import asyncio
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional
import uvicorn

app = FastAPI(title="Mock Customer APIs", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- Dati mock ---

CUSTOMERS = {
    "C001": {"id": "C001", "name": "Marco Rossi", "email": "marco.rossi@email.it", "phone": "+39 338 1234567", "segment": "premium", "since": "2019-03-15"},
    "C002": {"id": "C002", "name": "Giulia Bianchi", "email": "g.bianchi@email.it", "phone": "+39 347 9876543", "segment": "standard", "since": "2021-07-22"},
    "C003": {"id": "C003", "name": "Luca Ferrari", "email": "l.ferrari@email.it", "phone": "+39 329 5554321", "segment": "vip", "since": "2017-11-05"},
}

ORDERS = {
    "C001": [
        {"id": "ORD-2024-001", "date": "2024-11-20", "total": 245.90, "status": "delivered", "items": 3},
        {"id": "ORD-2024-002", "date": "2024-12-05", "total": 89.50, "status": "delivered", "items": 1},
        {"id": "ORD-2025-001", "date": "2025-01-15", "total": 412.00, "status": "shipped", "items": 5},
    ],
    "C002": [
        {"id": "ORD-2024-101", "date": "2024-10-10", "total": 67.00, "status": "delivered", "items": 2},
    ],
    "C003": [
        {"id": "ORD-2024-201", "date": "2024-09-01", "total": 1200.00, "status": "delivered", "items": 8},
        {"id": "ORD-2024-202", "date": "2024-12-20", "total": 890.00, "status": "delivered", "items": 6},
        {"id": "ORD-2025-201", "date": "2025-02-01", "total": 334.50, "status": "processing", "items": 2},
    ],
}

LOYALTY = {
    "C001": {"points": 1250, "tier": "Gold", "redeem_available": 250, "next_tier": "Platinum", "points_needed": 750},
    "C002": {"points": 180, "tier": "Bronze", "redeem_available": 50, "next_tier": "Silver", "points_needed": 320},
    "C003": {"points": 8900, "tier": "Platinum", "redeem_available": 1780, "next_tier": None, "points_needed": 0},
}

SUPPORT = {
    "C001": [
        {"id": "TKT-001", "date": "2024-10-15", "subject": "Ritardo spedizione", "status": "closed", "rating": 4},
        {"id": "TKT-002", "date": "2025-01-20", "subject": "Cambio indirizzo", "status": "closed", "rating": 5},
    ],
    "C002": [],
    "C003": [
        {"id": "TKT-201", "date": "2024-08-10", "subject": "Prodotto difettoso", "status": "closed", "rating": 3},
        {"id": "TKT-202", "date": "2025-01-05", "subject": "Fattura mancante", "status": "open", "rating": None},
    ],
}

RECOMMENDATIONS = {
    "premium": [
        {"id": "PROD-A", "name": "Smartwatch Pro X", "price": 299.00, "score": 0.92},
        {"id": "PROD-B", "name": "Auricolari Wireless Elite", "price": 189.00, "score": 0.88},
    ],
    "standard": [
        {"id": "PROD-C", "name": "Cuffie Bluetooth", "price": 59.99, "score": 0.85},
        {"id": "PROD-D", "name": "Cover Smartphone", "price": 15.00, "score": 0.80},
    ],
    "vip": [
        {"id": "PROD-E", "name": "Laptop Gaming 4K", "price": 1899.00, "score": 0.95},
        {"id": "PROD-F", "name": "Monitor UltraWide", "price": 749.00, "score": 0.91},
        {"id": "PROD-G", "name": "Tastiera Meccanica Pro", "price": 249.00, "score": 0.87},
    ],
}

# --- Endpoint ---

@app.get("/health")
async def health():
    return {"status": "ok", "service": "mock-api"}

@app.get("/customers/{customer_id}")
async def get_customer(customer_id: str):
    await asyncio.sleep(random.uniform(0.05, 0.15))  # simula latenza
    if customer_id not in CUSTOMERS:
        raise HTTPException(status_code=404, detail=f"Customer {customer_id} not found")
    return CUSTOMERS[customer_id]

@app.get("/customers/{customer_id}/orders")
async def get_orders(customer_id: str, limit: int = 10):
    await asyncio.sleep(random.uniform(0.1, 0.25))
    if customer_id not in CUSTOMERS:
        raise HTTPException(status_code=404, detail=f"Customer {customer_id} not found")
    orders = ORDERS.get(customer_id, [])
    return {"customer_id": customer_id, "total": len(orders), "orders": orders[:limit]}

@app.get("/customers/{customer_id}/loyalty")
async def get_loyalty(customer_id: str):
    await asyncio.sleep(random.uniform(0.05, 0.2))
    if customer_id not in CUSTOMERS:
        raise HTTPException(status_code=404, detail=f"Customer {customer_id} not found")
    return {"customer_id": customer_id, **LOYALTY.get(customer_id, {})}

@app.get("/customers/{customer_id}/support")
async def get_support(customer_id: str):
    await asyncio.sleep(random.uniform(0.1, 0.3))
    if customer_id not in CUSTOMERS:
        raise HTTPException(status_code=404, detail=f"Customer {customer_id} not found")
    tickets = SUPPORT.get(customer_id, [])
    return {
        "customer_id": customer_id,
        "total_tickets": len(tickets),
        "open_tickets": sum(1 for t in tickets if t["status"] == "open"),
        "avg_rating": round(sum(t["rating"] for t in tickets if t["rating"]) / max(1, sum(1 for t in tickets if t["rating"])), 1),
        "tickets": tickets
    }

@app.get("/customers/{customer_id}/recommendations")
async def get_recommendations(customer_id: str):
    await asyncio.sleep(random.uniform(0.15, 0.35))
    if customer_id not in CUSTOMERS:
        raise HTTPException(status_code=404, detail=f"Customer {customer_id} not found")
    segment = CUSTOMERS[customer_id]["segment"]
    recs = RECOMMENDATIONS.get(segment, [])
    return {"customer_id": customer_id, "segment": segment, "recommendations": recs}

if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8001, reload=True)
