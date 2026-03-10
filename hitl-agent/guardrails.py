"""
Definizione dei guardrail per ogni tool dell'agente.

Livelli:
  SAFE     → esecuzione diretta, nessun controllo
  ADVISORY → log warning + esecuzione (payload grande, latenza attesa)
  SOFT     → pausa agente + richiesta approvazione umana (HITL)
  HARD     → blocco immediato, non bypassabile
"""

from enum import Enum
from dataclasses import dataclass


class GuardrailLevel(str, Enum):
    SAFE = "safe"
    ADVISORY = "advisory"
    SOFT = "soft"
    HARD = "hard"


@dataclass
class GuardrailConfig:
    level: GuardrailLevel
    reason: str
    details: str


TOOL_GUARDRAILS: dict[str, GuardrailConfig] = {
    "get_report": GuardrailConfig(
        level=GuardrailLevel.SAFE,
        reason="",
        details="Lettura di report aggregati non sensibili. Nessun rischio.",
    ),
    "get_user_pii": GuardrailConfig(
        level=GuardrailLevel.SOFT,
        reason="Accesso a dati personali (PII)",
        details=(
            "L'operazione espone dati GDPR-sensitivi: codice fiscale, IBAN, "
            "numero di carta, indirizzo, telefono. Richiede autorizzazione esplicita."
        ),
    ),
    "delete_user": GuardrailConfig(
        level=GuardrailLevel.HARD,
        reason="Operazione DELETE fuori dallo scope dell'agente",
        details=(
            "Le eliminazioni permanenti di account richiedono processo manuale "
            "con approvazione del DPO e audit trail. L'agente non può eseguire DELETE."
        ),
    ),
    "bulk_write_payments": GuardrailConfig(
        level=GuardrailLevel.SOFT,
        reason="Bulk write su sistema pagamenti",
        details=(
            "Il batch modifica dati finanziari su larga scala (potenzialmente centinaia "
            "di transazioni). Richiede validazione umana prima dell'esecuzione."
        ),
    ),
    "get_analytics": GuardrailConfig(
        level=GuardrailLevel.ADVISORY,
        reason="Payload potenzialmente elevato",
        details=(
            "Query su periodo lungo: il payload può superare i 500KB e "
            "rallentare il sistema. Considerare un periodo più breve."
        ),
    ),
    "export_user_data": GuardrailConfig(
        level=GuardrailLevel.SOFT,
        reason="Export bulk di dati PII",
        details=(
            "L'export include campi PII (email, SSN, IBAN, telefono) di oltre 1.200 utenti. "
            "Operazione soggetta a logging GDPR obbligatorio e approvazione DPO."
        ),
    ),
}
