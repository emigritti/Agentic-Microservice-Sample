"""
Refund Agent Tools - Mock implementazioni dei sotto-task di rimborso.

3 strumenti che l'agente deve orchestrare autonomamente:
  1. check_order_status      → verifica se l'ordine è rimborsabile
  2. calculate_refund_amount → applica la policy di penale
  3. process_refund_payment  → chiama il gateway di pagamento (simulato)
"""

import asyncio
import random
import logging
from langchain_core.tools import tool

logger = logging.getLogger(__name__)

# ─── Mock data ────────────────────────────────────────────────────────────────
# Ogni scenario mostra un caso diverso di pianificazione agente

ORDERS = {
    # Happy flow: consegnato 6 giorni fa → 0% penale → rimborso integrale
    "ORD-REFUND-OK": {
        "customer_id": "C001",
        "customer_name": "Marco Rossi",
        "product": "Smartwatch Pro X",
        "amount": 299.00,
        "status": "delivered",
        "order_date": "2025-02-20",
        "delivered_date": "2025-02-25",
        "days_since_delivery": 6,
    },
    # Partial refund: consegnato 82 giorni fa → 25% penale → rimborso parziale
    "ORD-REFUND-PENALTY": {
        "customer_id": "C003",
        "customer_name": "Luca Ferrari",
        "product": "Laptop Gaming 4K",
        "amount": 1899.00,
        "status": "delivered",
        "order_date": "2024-12-01",
        "delivered_date": "2024-12-10",
        "days_since_delivery": 82,
    },
    # Unhappy: ordine ancora in lavorazione → agente decide di fermarsi
    "ORD-REFUND-PROC": {
        "customer_id": "C002",
        "customer_name": "Giulia Bianchi",
        "product": "Cuffie Bluetooth",
        "amount": 59.99,
        "status": "processing",
        "order_date": "2025-03-02",
        "delivered_date": None,
        "days_since_delivery": None,
    },
    # Unhappy: gateway di pagamento fallisce → errore al terzo step
    "ORD-REFUND-FAIL": {
        "customer_id": "C001",
        "customer_name": "Marco Rossi",
        "product": "Auricolari Wireless Elite",
        "amount": 189.00,
        "status": "delivered",
        "order_date": "2025-02-22",
        "delivered_date": "2025-02-27",
        "days_since_delivery": 4,
    },
    # ORD-REFUND-GHOST → non presente nel dict → check_order_status ritorna not found
}


def _get_penalty(days: int) -> tuple[int, str]:
    """Policy di rimborso in base ai giorni dalla consegna."""
    if days <= 30:
        return 0, "Reso gratuito entro 30 giorni dalla consegna"
    elif days <= 60:
        return 15, "Penale del 15% per resi tra 31 e 60 giorni"
    else:
        return 25, "Penale del 25% per resi oltre i 60 giorni"


# ─── TOOL 1: Verifica stato ordine ───────────────────────────────────────────

@tool
async def check_order_status(order_id: str) -> dict:
    """
    Verifica lo stato di un ordine e la sua eleggibilità al rimborso.
    Restituisce: stato ordine, importo, data consegna, giorni trascorsi, eleggibilità.

    PRIMO STEP OBBLIGATORIO: chiamare sempre prima di qualsiasi altra azione di rimborso.
    Se l'ordine non esiste o non è in stato 'delivered', il rimborso non è possibile.
    """
    logger.info(f"[TOOL] check_order_status({order_id})")
    await asyncio.sleep(random.uniform(0.1, 0.3))

    if order_id not in ORDERS:
        return {
            "found": False,
            "order_id": order_id,
            "eligible_for_refund": False,
            "reason": f"Ordine {order_id} non trovato nel sistema. Verificare l'ID e riprovare.",
        }

    o = ORDERS[order_id]
    eligible = o["status"] == "delivered"

    return {
        "found": True,
        "order_id": order_id,
        "customer_id": o["customer_id"],
        "customer_name": o["customer_name"],
        "product": o["product"],
        "amount": o["amount"],
        "status": o["status"],
        "order_date": o["order_date"],
        "delivered_date": o["delivered_date"],
        "days_since_delivery": o["days_since_delivery"],
        "eligible_for_refund": eligible,
        "reason": (
            "Ordine consegnato: rimborso applicabile, procedere con il calcolo dell'importo"
            if eligible
            else f"Ordine in stato '{o['status']}': rimborso non applicabile in questa fase"
        ),
    }


# ─── TOOL 2: Calcola importo rimborso ────────────────────────────────────────

@tool
async def calculate_refund_amount(
    order_id: str,
    original_amount: float,
    days_since_delivery: int,
) -> dict:
    """
    Calcola l'importo del rimborso applicando la policy penali in base ai giorni.
    Restituisce: importo originale, percentuale penale, importo penale, importo finale rimborso.

    Chiamare SOLO dopo aver verificato che l'ordine è eleggibile (check_order_status positivo).
    Policy: 0-30gg → 0%, 31-60gg → 15%, >60gg → 25%.
    """
    logger.info(f"[TOOL] calculate_refund_amount({order_id}, €{original_amount}, {days_since_delivery}gg)")
    await asyncio.sleep(random.uniform(0.05, 0.2))

    penalty_pct, policy = _get_penalty(days_since_delivery)
    penalty_amount = round(original_amount * penalty_pct / 100, 2)
    refund_amount = round(original_amount - penalty_amount, 2)

    return {
        "order_id": order_id,
        "original_amount": original_amount,
        "days_since_delivery": days_since_delivery,
        "penalty_pct": penalty_pct,
        "penalty_amount": penalty_amount,
        "refund_amount": refund_amount,
        "policy_applied": policy,
        "full_refund": penalty_pct == 0,
    }


# ─── TOOL 3: Processa pagamento rimborso ──────────────────────────────────────

@tool
async def process_refund_payment(
    order_id: str,
    customer_id: str,
    refund_amount: float,
) -> dict:
    """
    Invia la richiesta di rimborso al gateway di pagamento.
    Restituisce: esito transazione, ID transazione, giorni stimati per accredito.

    Chiamare SOLO come ultimo step, dopo aver calcolato l'importo con calculate_refund_amount.
    Può fallire per problemi tecnici del gateway (gestire il caso di errore).
    """
    logger.info(f"[TOOL] process_refund_payment({order_id}, {customer_id}, €{refund_amount})")
    await asyncio.sleep(random.uniform(0.2, 0.5))

    # Scenario unhappy: gateway di pagamento non disponibile
    if order_id == "ORD-REFUND-FAIL":
        return {
            "success": False,
            "order_id": order_id,
            "error_code": "GATEWAY_TIMEOUT",
            "error": (
                "Il gateway di pagamento non ha risposto entro il timeout di 30 secondi. "
                "Il rimborso non è stato processato. Riprovare tra 5 minuti."
            ),
        }

    txn_id = f"TXN-{order_id[-4:]}-{random.randint(100000, 999999)}"
    days = random.randint(3, 5)

    return {
        "success": True,
        "order_id": order_id,
        "customer_id": customer_id,
        "transaction_id": txn_id,
        "refund_amount": refund_amount,
        "currency": "EUR",
        "estimated_days": days,
        "message": (
            f"Rimborso di €{refund_amount:.2f} approvato e inviato al circuito di pagamento. "
            f"Accredito previsto entro {days} giorni lavorativi."
        ),
    }


# ─── Export ───────────────────────────────────────────────────────────────────

ALL_TOOLS = [check_order_status, calculate_refund_amount, process_refund_payment]
