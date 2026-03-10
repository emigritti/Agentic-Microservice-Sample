"""
Audit Mock API — simula il sistema di gestione note spese aziendali.

Endpoints esposti:
  GET  /expenses/{id}       → Nota spese con dettagli
  GET  /employees/{id}      → Profilo dipendente e livello approvazione
  GET  /policies/{category} → Policy aziendale per categoria
  GET  /budgets/{dept}      → Budget dipartimentale con residuo
  POST /approvals           → Registra approvazione nota spese
  POST /escalations         → Registra escalation a manager
  GET  /health              → Health check
"""

import asyncio
import random
from datetime import datetime
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
import uvicorn

app = FastAPI(title="Audit Mock API — Note Spese", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ─── DATI DIPENDENTI ──────────────────────────────────────────────────────────

EMPLOYEES = {
    "EMP-101": {
        "id": "EMP-101", "name": "Marco Bianchi", "role": "Software Engineer",
        "department": "Engineering", "level": "junior",
        "manager_id": "EMP-103", "email": "m.bianchi@company.it",
        "approval_limit": 500.0,
    },
    "EMP-102": {
        "id": "EMP-102", "name": "Laura Moretti", "role": "Sales Manager",
        "department": "Sales", "level": "manager",
        "manager_id": "EMP-104", "email": "l.moretti@company.it",
        "approval_limit": 2000.0,
    },
    "EMP-103": {
        "id": "EMP-103", "name": "Stefano Conti", "role": "Engineering Director",
        "department": "Engineering", "level": "director",
        "manager_id": "EMP-105", "email": "s.conti@company.it",
        "approval_limit": 5000.0,
    },
    "EMP-104": {
        "id": "EMP-104", "name": "Giulia Ferrari", "role": "VP Sales",
        "department": "Sales", "level": "vp",
        "manager_id": "EMP-105", "email": "g.ferrari@company.it",
        "approval_limit": 10000.0,
    },
    "EMP-105": {
        "id": "EMP-105", "name": "Roberto Sala", "role": "CTO",
        "department": "Executive", "level": "c-level",
        "manager_id": None, "email": "r.sala@company.it",
        "approval_limit": 999999.0,
    },
}


# ─── DATI NOTE SPESE ──────────────────────────────────────────────────────────

EXPENSE_REPORTS = {
    "EXP-001": {
        "id": "EXP-001",
        "employee_id": "EMP-101",
        "amount": 250.0,
        "currency": "EUR",
        "category": "software",
        "description": "Licenza annuale JetBrains IntelliJ IDEA per sviluppo backend",
        "receipt_attached": True,
        "submission_date": "2026-03-01",
        "project_code": "ENG-2026-Q1",
        "department": "Engineering",
    },
    "EXP-002": {
        "id": "EXP-002",
        "employee_id": "EMP-102",
        "amount": 1500.0,
        "currency": "EUR",
        "category": "conference",
        "description": "Partecipazione SalesForce World Tour Milano 2026 — biglietto + volo",
        "receipt_attached": True,
        "submission_date": "2026-02-28",
        "project_code": "SALES-2026-Q1",
        "department": "Sales",
    },
    "EXP-003": {
        "id": "EXP-003",
        "employee_id": "EMP-101",
        "amount": 89.0,
        "currency": "EUR",
        "category": "meals",
        "description": "Pranzo di lavoro con cliente prospect — Ristorante Il Mulino, Milano",
        "receipt_attached": False,
        "submission_date": "2026-03-02",
        "project_code": "ENG-2026-Q1",
        "department": "Engineering",
    },
    "EXP-004": {
        "id": "EXP-004",
        "employee_id": "EMP-102",
        "amount": 450.0,
        "currency": "EUR",
        "category": "travel",
        "description": "Trasferta Roma → Milano per meeting cliente Acme Corp",
        "receipt_attached": True,
        "submission_date": "2026-03-03",
        "project_code": "SALES-MKT-Q1",
        "department": "Marketing",
    },
    "EXP-005": {
        "id": "EXP-005",
        "employee_id": "EMP-103",
        "amount": 3200.0,
        "currency": "EUR",
        "category": "hardware",
        "description": "MacBook Pro M3 Max per workstation sviluppo AI/ML — upgrade necessario",
        "receipt_attached": True,
        "submission_date": "2026-03-04",
        "project_code": "ENG-AI-2026",
        "department": "Engineering",
    },
}


# ─── POLICY AZIENDALI ─────────────────────────────────────────────────────────

POLICIES = {
    "software": {
        "category": "software",
        "max_amount": 500.0,
        "requires_receipt": True,
        "requires_approval_above": 200.0,
        "escalate_above": 500.0,
        "manager_approval_required": False,
        "notes": "Licenze software per uso lavorativo. Approvazione manager per importi > €200.",
        "budget_code": "IT-SOFTWARE",
    },
    "conference": {
        "category": "conference",
        "max_amount": 1000.0,
        "requires_receipt": True,
        "requires_approval_above": 0.0,
        "escalate_above": 1000.0,
        "manager_approval_required": True,
        "notes": "Conferenze e formazione. Sempre approvazione manager. Escalation oltre €1000.",
        "budget_code": "HR-TRAINING",
    },
    "meals": {
        "category": "meals",
        "max_amount": 150.0,
        "requires_receipt": True,
        "requires_approval_above": 50.0,
        "escalate_above": 150.0,
        "manager_approval_required": False,
        "notes": "Pasti di lavoro. Ricevuta sempre obbligatoria. Max €150 per evento.",
        "budget_code": "G&A-MEALS",
    },
    "travel": {
        "category": "travel",
        "max_amount": 800.0,
        "requires_receipt": True,
        "requires_approval_above": 0.0,
        "escalate_above": 800.0,
        "manager_approval_required": True,
        "notes": "Trasferte aziendali. Prenotazione anticipata richiesta. Escalation oltre €800.",
        "budget_code": "G&A-TRAVEL",
    },
    "hardware": {
        "category": "hardware",
        "max_amount": 1000.0,
        "requires_receipt": True,
        "requires_approval_above": 0.0,
        "escalate_above": 1000.0,
        "manager_approval_required": True,
        "notes": "Hardware e attrezzatura. Approvazione manager sempre necessaria. CTO per importi > €3000.",
        "budget_code": "IT-HARDWARE",
    },
}


# ─── BUDGET DIPARTIMENTALI ────────────────────────────────────────────────────

BUDGETS = {
    "Engineering": {
        "department": "Engineering",
        "annual_budget": 50000.0,
        "spent_ytd": 12400.0,
        "committed": 3800.0,
        "available": 33800.0,
        "budget_owner": "EMP-103",
        "fiscal_year": "2026",
        "last_updated": "2026-03-01",
    },
    "Sales": {
        "department": "Sales",
        "annual_budget": 30000.0,
        "spent_ytd": 18500.0,
        "committed": 2100.0,
        "available": 9400.0,
        "budget_owner": "EMP-104",
        "fiscal_year": "2026",
        "last_updated": "2026-03-01",
    },
    "Marketing": {
        "department": "Marketing",
        "annual_budget": 15000.0,
        "spent_ytd": 14800.0,
        "committed": 600.0,
        "available": -400.0,  # Budget esaurito
        "budget_owner": "EMP-104",
        "fiscal_year": "2026",
        "last_updated": "2026-03-01",
    },
}


# ─── STORE IN-MEMORY ──────────────────────────────────────────────────────────

_approvals: list[dict] = []
_escalations: list[dict] = []


# ─── ENDPOINTS ────────────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    return {
        "status": "ok",
        "service": "audit-mock-api",
        "resources": ["expenses", "employees", "policies", "budgets", "approvals", "escalations"],
    }


@app.get("/expenses/{expense_id}")
async def get_expense(expense_id: str):
    """Recupera una nota spese per ID."""
    await asyncio.sleep(random.uniform(0.04, 0.12))
    if expense_id not in EXPENSE_REPORTS:
        raise HTTPException(404, f"Nota spese {expense_id} non trovata")
    exp = EXPENSE_REPORTS[expense_id].copy()
    # Arricchisce con il nome del dipendente
    emp = EMPLOYEES.get(exp["employee_id"], {})
    exp["employee_name"] = emp.get("name", "Sconosciuto")
    exp["employee_role"] = emp.get("role", "")
    return exp


@app.get("/employees/{employee_id}")
async def get_employee(employee_id: str):
    """Recupera profilo dipendente con limite di approvazione."""
    await asyncio.sleep(random.uniform(0.03, 0.1))
    if employee_id not in EMPLOYEES:
        raise HTTPException(404, f"Dipendente {employee_id} non trovato")
    emp = EMPLOYEES[employee_id].copy()
    # Aggiunge info manager
    if emp.get("manager_id") and emp["manager_id"] in EMPLOYEES:
        mgr = EMPLOYEES[emp["manager_id"]]
        emp["manager_name"] = mgr["name"]
        emp["manager_email"] = mgr["email"]
    return emp


@app.get("/policies/{category}")
async def get_policy(category: str):
    """Recupera la policy aziendale per categoria di spesa."""
    await asyncio.sleep(random.uniform(0.02, 0.08))
    if category not in POLICIES:
        raise HTTPException(404, f"Policy per categoria '{category}' non trovata")
    return POLICIES[category]


@app.get("/budgets/{department}")
async def get_budget(department: str):
    """Recupera il budget residuo del dipartimento."""
    await asyncio.sleep(random.uniform(0.03, 0.1))
    if department not in BUDGETS:
        raise HTTPException(404, f"Budget per dipartimento '{department}' non trovato")
    budget = BUDGETS[department].copy()
    budget["is_exhausted"] = budget["available"] <= 0
    budget["utilization_pct"] = round(
        (budget["spent_ytd"] + budget["committed"]) / budget["annual_budget"] * 100, 1
    )
    return budget


@app.post("/approvals")
async def register_approval(body: dict):
    """Registra l'approvazione di una nota spese."""
    await asyncio.sleep(random.uniform(0.05, 0.15))
    expense_id = body.get("expense_id")
    if not expense_id or expense_id not in EXPENSE_REPORTS:
        raise HTTPException(404, "Nota spese non trovata")
    approval = {
        "approval_id": f"APR-{len(_approvals) + 1:04d}",
        "expense_id": expense_id,
        "approved_by": body.get("approved_by", "SYSTEM"),
        "decision": "approved",
        "notes": body.get("notes", ""),
        "timestamp": datetime.utcnow().isoformat() + "Z",
    }
    _approvals.append(approval)
    return approval


@app.post("/escalations")
async def register_escalation(body: dict):
    """Registra un'escalation a manager superiore."""
    await asyncio.sleep(random.uniform(0.05, 0.15))
    expense_id = body.get("expense_id")
    if not expense_id or expense_id not in EXPENSE_REPORTS:
        raise HTTPException(404, "Nota spese non trovata")
    escalation = {
        "escalation_id": f"ESC-{len(_escalations) + 1:04d}",
        "expense_id": expense_id,
        "escalated_to": body.get("escalated_to", "manager"),
        "reason": body.get("reason", ""),
        "priority": body.get("priority", "normal"),
        "timestamp": datetime.utcnow().isoformat() + "Z",
    }
    _escalations.append(escalation)
    return escalation


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8007, reload=True)
