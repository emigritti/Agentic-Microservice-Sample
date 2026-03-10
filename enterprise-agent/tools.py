"""
Tool definitions per l'Enterprise Integration Agent.

Ogni tool corrisponde a un endpoint REST di uno specifico sistema aziendale.
L'agente sceglie autonomamente quali tool chiamare in base alla query.

Mappa sistema → tool:
  inventory : check_stock, create_reorder
  hr        : get_employee_info, get_team_status
  crm       : get_account_info, get_account_deals
  finance   : get_invoice, send_payment_reminder
"""

import httpx
from langchain_core.tools import tool
from config import settings
import logging

logger = logging.getLogger(__name__)

# Dizionario system lookup usato dall'agente per emettere l'evento SSE corretto
TOOL_SYSTEM_MAP: dict[str, str] = {
    "check_stock": "inventory",
    "create_reorder": "inventory",
    "get_employee_info": "hr",
    "get_team_status": "hr",
    "get_account_info": "crm",
    "get_account_deals": "crm",
    "get_invoice": "finance",
    "send_payment_reminder": "finance",
}


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=settings.ENTERPRISE_API_URL, timeout=15.0)


# ─── INVENTORY ────────────────────────────────────────────────────────────────

@tool
async def check_stock(product_id: str) -> dict:
    """
    Verifica il livello di stock di un prodotto nel sistema di magazzino.
    Restituisce: quantità disponibile, stock minimo, se è sotto soglia e se serve riordino.
    Utile per rispondere a domande sulla disponibilità prodotti.
    [Sistema: Inventory Management]
    """
    logger.info(f"[TOOL] check_stock({product_id})")
    async with _client() as c:
        try:
            r = await c.get(f"/inventory/products/{product_id}")
            r.raise_for_status()
            return r.json()
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                return {"error": f"Prodotto {product_id} non trovato nel magazzino"}
            return {"error": f"Inventory API error: {e.response.status_code}"}
        except httpx.RequestError as e:
            return {"error": f"Magazzino non raggiungibile: {str(e)}"}


@tool
async def create_reorder(product_id: str, quantity: int) -> dict:
    """
    Crea un ordine di acquisto (purchase order) per riassortire un prodotto.
    Usare SOLO quando la richiesta lo prevede esplicitamente o quando il riordino è urgente.
    Restituisce: ID ordine, valore totale, fornitore, data consegna stimata.
    [Sistema: Inventory Management — azione WRITE]
    """
    logger.info(f"[TOOL] create_reorder({product_id}, qty={quantity})")
    async with _client() as c:
        try:
            r = await c.post(
                "/inventory/purchase-orders",
                json={"product_id": product_id, "quantity": quantity},
            )
            r.raise_for_status()
            return r.json()
        except httpx.HTTPStatusError as e:
            return {"error": f"Errore creazione ordine: {e.response.status_code}"}
        except httpx.RequestError as e:
            return {"error": f"Magazzino non raggiungibile: {str(e)}"}


# ─── HR ───────────────────────────────────────────────────────────────────────

@tool
async def get_employee_info(employee_id: str) -> dict:
    """
    Recupera le informazioni di un dipendente dal sistema HR.
    Restituisce: nome, ruolo, team di appartenenza, email aziendale.
    Usare per identificare chi gestisce un account o un progetto.
    [Sistema: Human Resources]
    """
    logger.info(f"[TOOL] get_employee_info({employee_id})")
    async with _client() as c:
        try:
            r = await c.get(f"/hr/employees/{employee_id}")
            r.raise_for_status()
            return r.json()
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                return {"error": f"Dipendente {employee_id} non trovato"}
            return {"error": f"HR API error: {e.response.status_code}"}
        except httpx.RequestError as e:
            return {"error": f"Sistema HR non raggiungibile: {str(e)}"}


@tool
async def get_team_status(team_id: str) -> dict:
    """
    Recupera lo stato e il carico di lavoro di un team dal sistema HR.
    Restituisce: capacità utilizzata (%), task aperti, disponibilità, progetti in corso, membri.
    Usare per valutare se un team può prendere in carico un lavoro urgente.
    [Sistema: Human Resources]
    """
    logger.info(f"[TOOL] get_team_status({team_id})")
    async with _client() as c:
        try:
            r = await c.get(f"/hr/teams/{team_id}")
            r.raise_for_status()
            return r.json()
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                return {"error": f"Team {team_id} non trovato"}
            return {"error": f"HR API error: {e.response.status_code}"}
        except httpx.RequestError as e:
            return {"error": f"Sistema HR non raggiungibile: {str(e)}"}


# ─── CRM ──────────────────────────────────────────────────────────────────────

@tool
async def get_account_info(account_id: str) -> dict:
    """
    Recupera i dettagli di un account cliente dal CRM.
    Restituisce: nome, settore, tier (enterprise/smb/mid-market), valore annuale,
    responsabile (owner), contatto principale, ordini pending.
    [Sistema: CRM — Vendite]
    """
    logger.info(f"[TOOL] get_account_info({account_id})")
    async with _client() as c:
        try:
            r = await c.get(f"/crm/accounts/{account_id}")
            r.raise_for_status()
            return r.json()
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                return {"error": f"Account {account_id} non trovato nel CRM"}
            return {"error": f"CRM API error: {e.response.status_code}"}
        except httpx.RequestError as e:
            return {"error": f"CRM non raggiungibile: {str(e)}"}


@tool
async def get_account_deals(account_id: str) -> dict:
    """
    Recupera i deal (opportunità di vendita) di un account dal CRM.
    Restituisce: lista deal con valore, stage (proposal/negotiation/won/lost),
    probabilità di chiusura, data prevista, prodotti inclusi.
    [Sistema: CRM — Vendite]
    """
    logger.info(f"[TOOL] get_account_deals({account_id})")
    async with _client() as c:
        try:
            r = await c.get(f"/crm/accounts/{account_id}/deals")
            r.raise_for_status()
            return r.json()
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                return {"error": f"Account {account_id} non trovato nel CRM"}
            return {"error": f"CRM API error: {e.response.status_code}"}
        except httpx.RequestError as e:
            return {"error": f"CRM non raggiungibile: {str(e)}"}


# ─── FINANCE ──────────────────────────────────────────────────────────────────

@tool
async def get_invoice(invoice_id: str) -> dict:
    """
    Recupera lo stato di una fattura dal sistema contabile.
    Restituisce: importo, stato (paid/pending/overdue), giorni di ritardo,
    cliente, contatto e responsabile account.
    [Sistema: Finance — Contabilità]
    """
    logger.info(f"[TOOL] get_invoice({invoice_id})")
    async with _client() as c:
        try:
            r = await c.get(f"/finance/invoices/{invoice_id}")
            r.raise_for_status()
            return r.json()
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                return {"error": f"Fattura {invoice_id} non trovata"}
            return {"error": f"Finance API error: {e.response.status_code}"}
        except httpx.RequestError as e:
            return {"error": f"Sistema Finance non raggiungibile: {str(e)}"}


@tool
async def send_payment_reminder(account_id: str, invoice_id: str) -> dict:
    """
    Invia un sollecito di pagamento via email per una fattura scaduta.
    CONDIZIONE: usare solo se lo stato della fattura è 'overdue'.
    Restituisce: ID sollecito, email destinatario, importo, conferma invio.
    [Sistema: Finance — Contabilità · azione WRITE]
    """
    logger.info(f"[TOOL] send_payment_reminder(account={account_id}, invoice={invoice_id})")
    async with _client() as c:
        try:
            r = await c.post(
                "/finance/payment-reminders",
                json={"account_id": account_id, "invoice_id": invoice_id},
            )
            r.raise_for_status()
            return r.json()
        except httpx.HTTPStatusError as e:
            return {"error": f"Errore invio sollecito: {e.response.status_code}"}
        except httpx.RequestError as e:
            return {"error": f"Sistema Finance non raggiungibile: {str(e)}"}


# ─── Export ───────────────────────────────────────────────────────────────────

ALL_TOOLS = [
    check_stock,
    create_reorder,
    get_employee_info,
    get_team_status,
    get_account_info,
    get_account_deals,
    get_invoice,
    send_payment_reminder,
]
