"""
Enterprise Mock API — simula 4 sistemi aziendali distinti.

Sistemi esposti:
  - /inventory/*  → Magazzino (stock, purchase orders)
  - /hr/*         → Risorse Umane (dipendenti, team)
  - /crm/*        → CRM / Vendite (account, deal)
  - /finance/*    → Contabilità (fatture, solleciti)
"""

import random
import asyncio
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
import uvicorn

app = FastAPI(title="Enterprise Mock APIs", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ─── DATI INVENTORY ───────────────────────────────────────────────────────────

PRODUCTS = {
    "PROD-001": {
        "id": "PROD-001", "name": "Laptop Pro X1", "category": "Electronics",
        "stock": 12, "min_stock": 20, "unit_price": 1299.00, "supplier": "TechDistrib SRL",
        "warehouse": "Milano A3",
    },
    "PROD-002": {
        "id": "PROD-002", "name": "Monitor UltraWide 34\"", "category": "Electronics",
        "stock": 3, "min_stock": 15, "unit_price": 749.00, "supplier": "DisplayCo Italia",
        "warehouse": "Milano B1",
    },
    "PROD-003": {
        "id": "PROD-003", "name": "Tastiera Meccanica Pro", "category": "Accessories",
        "stock": 45, "min_stock": 10, "unit_price": 249.00, "supplier": "InputDevices EU",
        "warehouse": "Roma C2",
    },
    "PROD-004": {
        "id": "PROD-004", "name": "Server Rack 2U", "category": "Infrastructure",
        "stock": 2, "min_stock": 5, "unit_price": 4500.00, "supplier": "ServerTech SpA",
        "warehouse": "Milano A1",
    },
}

_purchase_orders: list[dict] = []


# ─── DATI HR ──────────────────────────────────────────────────────────────────

EMPLOYEES = {
    "EMP-001": {
        "id": "EMP-001", "name": "Sofia Conti", "role": "Account Executive",
        "team_id": "TEAM-SALES", "email": "s.conti@company.it", "active": True,
    },
    "EMP-002": {
        "id": "EMP-002", "name": "Marco Ferretti", "role": "Senior Developer",
        "team_id": "TEAM-DEV", "email": "m.ferretti@company.it", "active": True,
    },
    "EMP-003": {
        "id": "EMP-003", "name": "Laura Ricci", "role": "Finance Manager",
        "team_id": "TEAM-FIN", "email": "l.ricci@company.it", "active": True,
    },
    "EMP-004": {
        "id": "EMP-004", "name": "Andrea Greco", "role": "Account Manager",
        "team_id": "TEAM-SALES", "email": "a.greco@company.it", "active": True,
    },
}

TEAMS = {
    "TEAM-SALES": {
        "id": "TEAM-SALES", "name": "Sales Team",
        "members": ["EMP-001", "EMP-004"],
        "open_tasks": 8, "capacity_pct": 85, "availability": "limited",
        "ongoing_projects": ["Acme Corp renewal Q1", "TechStart onboarding", "Target Q1: €450k"],
    },
    "TEAM-DEV": {
        "id": "TEAM-DEV", "name": "Development Team",
        "members": ["EMP-002"],
        "open_tasks": 12, "capacity_pct": 95, "availability": "busy",
        "ongoing_projects": ["API v2 migration", "Security audit", "Customer portal"],
    },
    "TEAM-FIN": {
        "id": "TEAM-FIN", "name": "Finance Team",
        "members": ["EMP-003"],
        "open_tasks": 5, "capacity_pct": 60, "availability": "available",
        "ongoing_projects": ["Q4 closing", "Budget 2025 review"],
    },
}


# ─── DATI CRM ─────────────────────────────────────────────────────────────────

ACCOUNTS = {
    "ACC-ACME": {
        "id": "ACC-ACME", "name": "Acme Corporation", "industry": "Manufacturing",
        "tier": "enterprise", "owner_id": "EMP-001",
        "annual_value": 280000.00, "contact": "John Smith",
        "contact_email": "j.smith@acme.com", "since": "2021-03-10",
        "pending_order": {"product_id": "PROD-001", "quantity": 15, "requested_date": "2025-03-15"},
    },
    "ACC-TECH": {
        "id": "ACC-TECH", "name": "TechStart SRL", "industry": "Software",
        "tier": "smb", "owner_id": "EMP-004",
        "annual_value": 48000.00, "contact": "Valentina Moro",
        "contact_email": "v.moro@techstart.it", "since": "2024-01-20",
        "pending_order": None,
    },
    "ACC-GLOBEX": {
        "id": "ACC-GLOBEX", "name": "Globex Industries", "industry": "Retail",
        "tier": "mid-market", "owner_id": "EMP-001",
        "annual_value": 125000.00, "contact": "Roberto Neri",
        "contact_email": "r.neri@globex.it", "since": "2022-07-01",
        "pending_order": None,
    },
}

DEALS = {
    "ACC-ACME": [
        {
            "id": "DEAL-001", "name": "Rinnovo Enterprise 2025", "value": 280000.00,
            "stage": "negotiation", "probability": 80, "close_date": "2025-03-31",
            "products": ["PROD-001", "PROD-003"],
            "notes": "In attesa conferma disponibilità PROD-001 per chiudere",
        },
    ],
    "ACC-TECH": [
        {
            "id": "DEAL-002", "name": "Startup Pack Q1", "value": 48000.00,
            "stage": "proposal", "probability": 65, "close_date": "2025-04-15",
            "products": ["PROD-002", "PROD-003"], "notes": "Offerta inviata, attesa feedback",
        },
        {
            "id": "DEAL-003", "name": "Supporto Premium 12m", "value": 12000.00,
            "stage": "won", "probability": 100, "close_date": "2025-02-01",
            "products": [], "notes": "Contratto firmato e attivo",
        },
    ],
    "ACC-GLOBEX": [],
}


# ─── DATI FINANCE ─────────────────────────────────────────────────────────────

INVOICES = {
    "FAT-2025-001": {
        "id": "FAT-2025-001", "account_id": "ACC-ACME", "amount": 45000.00,
        "issue_date": "2025-01-15", "due_date": "2025-02-14",
        "status": "overdue", "days_overdue": 18,
        "description": "Fornitura hardware Q4 2024 — Lotto 3",
    },
    "FAT-2025-002": {
        "id": "FAT-2025-002", "account_id": "ACC-TECH", "amount": 12000.00,
        "issue_date": "2025-02-01", "due_date": "2025-03-03",
        "status": "paid", "days_overdue": 0,
        "description": "Supporto Premium Q1 2025",
    },
    "FAT-2025-003": {
        "id": "FAT-2025-003", "account_id": "ACC-GLOBEX", "amount": 28500.00,
        "issue_date": "2025-02-10", "due_date": "2025-03-12",
        "status": "pending", "days_overdue": 0,
        "description": "Progetto Retail Analytics — Fase 2",
    },
}

_reminders_sent: list[dict] = []


# ─── ENDPOINTS ────────────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    return {
        "status": "ok",
        "service": "enterprise-mock-api",
        "systems": ["inventory", "hr", "crm", "finance"],
    }


# Inventory ───────────────────────────────────────────────────────────────────

@app.get("/inventory/products/{product_id}")
async def get_product(product_id: str):
    await asyncio.sleep(random.uniform(0.05, 0.15))
    if product_id not in PRODUCTS:
        raise HTTPException(404, f"Prodotto {product_id} non trovato nel magazzino")
    p = PRODUCTS[product_id].copy()
    p["below_min_stock"] = p["stock"] < p["min_stock"]
    p["reorder_suggested"] = p["stock"] < p["min_stock"]
    p["stock_level"] = (
        "critical" if p["stock"] < p["min_stock"] * 0.3
        else "low" if p["stock"] < p["min_stock"]
        else "ok"
    )
    return p


@app.post("/inventory/purchase-orders")
async def create_purchase_order(body: dict):
    await asyncio.sleep(random.uniform(0.1, 0.25))
    product_id = body.get("product_id")
    quantity = int(body.get("quantity", 0))
    if not product_id or product_id not in PRODUCTS:
        raise HTTPException(404, "Prodotto non trovato")
    if quantity <= 0:
        raise HTTPException(400, "Quantità deve essere > 0")
    product = PRODUCTS[product_id]
    order = {
        "order_id": f"PO-{len(_purchase_orders) + 1:04d}",
        "product_id": product_id,
        "product_name": product["name"],
        "quantity": quantity,
        "unit_price": product["unit_price"],
        "total_value": round(quantity * product["unit_price"], 2),
        "supplier": product["supplier"],
        "estimated_delivery": "2025-03-25",
        "status": "created",
        "created_at": "2025-03-04T10:30:00",
    }
    _purchase_orders.append(order)
    return order


# HR ──────────────────────────────────────────────────────────────────────────

@app.get("/hr/employees/{employee_id}")
async def get_employee(employee_id: str):
    await asyncio.sleep(random.uniform(0.05, 0.12))
    if employee_id not in EMPLOYEES:
        raise HTTPException(404, f"Dipendente {employee_id} non trovato")
    return EMPLOYEES[employee_id]


@app.get("/hr/teams/{team_id}")
async def get_team(team_id: str):
    await asyncio.sleep(random.uniform(0.05, 0.15))
    if team_id not in TEAMS:
        raise HTTPException(404, f"Team {team_id} non trovato")
    team = TEAMS[team_id].copy()
    team["members_detail"] = [
        EMPLOYEES[e] for e in team["members"] if e in EMPLOYEES
    ]
    return team


# CRM ─────────────────────────────────────────────────────────────────────────

@app.get("/crm/accounts/{account_id}")
async def get_account(account_id: str):
    await asyncio.sleep(random.uniform(0.05, 0.15))
    if account_id not in ACCOUNTS:
        raise HTTPException(404, f"Account {account_id} non trovato nel CRM")
    acc = ACCOUNTS[account_id].copy()
    owner_id = acc.get("owner_id")
    if owner_id in EMPLOYEES:
        acc["owner"] = EMPLOYEES[owner_id]
    return acc


@app.get("/crm/accounts/{account_id}/deals")
async def get_account_deals(account_id: str):
    await asyncio.sleep(random.uniform(0.08, 0.2))
    if account_id not in ACCOUNTS:
        raise HTTPException(404, f"Account {account_id} non trovato nel CRM")
    deals = DEALS.get(account_id, [])
    open_value = sum(d["value"] for d in deals if d["stage"] not in ("won", "lost"))
    return {
        "account_id": account_id,
        "account_name": ACCOUNTS[account_id]["name"],
        "deals": deals,
        "total_open_value": round(open_value, 2),
        "deals_count": len(deals),
    }


# Finance ─────────────────────────────────────────────────────────────────────

@app.get("/finance/invoices/{invoice_id}")
async def get_invoice(invoice_id: str):
    await asyncio.sleep(random.uniform(0.05, 0.15))
    if invoice_id not in INVOICES:
        raise HTTPException(404, f"Fattura {invoice_id} non trovata")
    inv = INVOICES[invoice_id].copy()
    acc = ACCOUNTS.get(inv["account_id"], {})
    inv["account_name"] = acc.get("name", "Sconosciuto")
    inv["account_contact"] = acc.get("contact", "")
    inv["account_contact_email"] = acc.get("contact_email", "")
    inv["account_owner_id"] = acc.get("owner_id", "")
    return inv


@app.post("/finance/payment-reminders")
async def send_payment_reminder(body: dict):
    await asyncio.sleep(random.uniform(0.1, 0.25))
    invoice_id = body.get("invoice_id")
    account_id = body.get("account_id")
    if not invoice_id or invoice_id not in INVOICES:
        raise HTTPException(404, "Fattura non trovata")
    inv = INVOICES[invoice_id]
    if inv["status"] != "overdue":
        return {
            "sent": False,
            "reason": f"Fattura in stato '{inv['status']}', sollecito non necessario",
        }
    acc = ACCOUNTS.get(account_id or inv["account_id"], {})
    reminder = {
        "reminder_id": f"REM-{len(_reminders_sent) + 1:04d}",
        "invoice_id": invoice_id,
        "account_id": account_id or inv["account_id"],
        "account_name": acc.get("name", "Sconosciuto"),
        "contact_email": acc.get("contact_email", ""),
        "amount_due": inv["amount"],
        "days_overdue": inv["days_overdue"],
        "sent": True,
        "channel": "email",
        "timestamp": "2025-03-04T10:30:00",
    }
    _reminders_sent.append(reminder)
    return reminder


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8003, reload=True)
