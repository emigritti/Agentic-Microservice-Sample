"""
Tool definitions per l'Audit Agent — Approvazione Note Spese.

Ogni tool corrisponde a un endpoint REST del sistema di gestione spese.
La sequenza raccomandata è:
  1. get_expense_report     → dati base della nota spese
  2. get_employee_profile   → profilo richiedente e limite approvazione
  3. get_company_policy     → policy per categoria di spesa
  4. check_department_budget → disponibilità budget dipartimentale
  5. approve_expense        → emette approvazione (WRITE)
     oppure
     escalate_to_manager    → escalation a manager superiore (WRITE)
"""

import httpx
import logging
from langchain_core.tools import tool
from config import settings

logger = logging.getLogger(__name__)


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=settings.AUDIT_API_URL, timeout=15.0)


# ─── READ TOOLS ───────────────────────────────────────────────────────────────

@tool
async def get_expense_report(expense_id: str) -> dict:
    """
    Recupera i dettagli completi di una nota spese dal sistema.
    Restituisce: importo, categoria, descrizione, ricevuta allegata, dipendente richiedente.
    Usa questo tool PRIMA di qualsiasi valutazione.
    """
    logger.info(f"[TOOL] get_expense_report({expense_id})")
    async with _client() as c:
        try:
            r = await c.get(f"/expenses/{expense_id}")
            r.raise_for_status()
            return r.json()
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                return {"error": f"Nota spese {expense_id} non trovata"}
            return {"error": f"API error: {e.response.status_code}"}
        except httpx.RequestError as e:
            return {"error": f"Sistema non raggiungibile: {str(e)}"}


@tool
async def get_employee_profile(employee_id: str) -> dict:
    """
    Recupera il profilo del dipendente incluso il limite di approvazione e il manager.
    Restituisce: nome, ruolo, livello, limite_approvazione, manager_id.
    Necessario per verificare se il richiedente ha anomalie di compliance.
    """
    logger.info(f"[TOOL] get_employee_profile({employee_id})")
    async with _client() as c:
        try:
            r = await c.get(f"/employees/{employee_id}")
            r.raise_for_status()
            return r.json()
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                return {"error": f"Dipendente {employee_id} non trovato"}
            return {"error": f"HR API error: {e.response.status_code}"}
        except httpx.RequestError as e:
            return {"error": f"Sistema HR non raggiungibile: {str(e)}"}


@tool
async def get_company_policy(category: str) -> dict:
    """
    Recupera la policy aziendale per una specifica categoria di spesa.
    Categorie valide: software, conference, meals, travel, hardware.
    Restituisce: importo_massimo, ricevuta_obbligatoria, soglia_escalation, note.
    """
    logger.info(f"[TOOL] get_company_policy({category})")
    async with _client() as c:
        try:
            r = await c.get(f"/policies/{category}")
            r.raise_for_status()
            return r.json()
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                return {"error": f"Policy per categoria '{category}' non trovata"}
            return {"error": f"Policy API error: {e.response.status_code}"}
        except httpx.RequestError as e:
            return {"error": f"Sistema policy non raggiungibile: {str(e)}"}


@tool
async def check_department_budget(department: str) -> dict:
    """
    Verifica la disponibilità di budget nel dipartimento specificato.
    Restituisce: budget_annuale, speso_ytd, impegnato, disponibile, is_exhausted.
    Necessario per decisioni su spese che impattano budget dipartimentale.
    """
    logger.info(f"[TOOL] check_department_budget({department})")
    async with _client() as c:
        try:
            r = await c.get(f"/budgets/{department}")
            r.raise_for_status()
            return r.json()
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                return {"error": f"Budget per dipartimento '{department}' non trovato"}
            return {"error": f"Budget API error: {e.response.status_code}"}
        except httpx.RequestError as e:
            return {"error": f"Sistema budget non raggiungibile: {str(e)}"}


# ─── WRITE TOOLS ──────────────────────────────────────────────────────────────

@tool
async def approve_expense(expense_id: str, notes: str = "") -> dict:
    """
    Approva una nota spese dopo aver verificato tutti i criteri.
    CONDIZIONI per l'approvazione: importo entro policy, ricevuta presente, budget disponibile.
    Restituisce: ID approvazione, timestamp, conferma.
    [azione WRITE — usare solo dopo verifica completa di tutti i criteri]
    """
    logger.info(f"[TOOL] approve_expense({expense_id})")
    async with _client() as c:
        try:
            r = await c.post(
                "/approvals",
                json={"expense_id": expense_id, "approved_by": "AUDIT-AGENT", "notes": notes},
            )
            r.raise_for_status()
            return r.json()
        except httpx.HTTPStatusError as e:
            return {"error": f"Errore approvazione: {e.response.status_code}"}
        except httpx.RequestError as e:
            return {"error": f"Sistema non raggiungibile: {str(e)}"}


@tool
async def escalate_to_manager(expense_id: str, reason: str, escalated_to: str = "manager", priority: str = "normal") -> dict:
    """
    Scala la nota spese a un manager superiore per revisione manuale.
    Usare quando: importo supera policy, budget esaurito, ricevuta mancante, o CTO richiesto.
    escalated_to: 'manager' | 'director' | 'vp' | 'cto'
    priority: 'normal' | 'urgent'
    Restituisce: ID escalation, destinatario, motivo, timestamp.
    [azione WRITE]
    """
    logger.info(f"[TOOL] escalate_to_manager({expense_id}, to={escalated_to})")
    async with _client() as c:
        try:
            r = await c.post(
                "/escalations",
                json={
                    "expense_id": expense_id,
                    "escalated_to": escalated_to,
                    "reason": reason,
                    "priority": priority,
                },
            )
            r.raise_for_status()
            return r.json()
        except httpx.HTTPStatusError as e:
            return {"error": f"Errore escalation: {e.response.status_code}"}
        except httpx.RequestError as e:
            return {"error": f"Sistema non raggiungibile: {str(e)}"}


# ─── Export ───────────────────────────────────────────────────────────────────

ALL_TOOLS = [
    get_expense_report,
    get_employee_profile,
    get_company_policy,
    check_department_budget,
    approve_expense,
    escalate_to_manager,
]
