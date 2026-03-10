# Modulo: `refund-agent/tools.py`

Definisce i tre LangChain tool del Refund Agent e il mock data store embedded. A differenza dei tool di `agent-service/tools.py` (che fanno chiamate HTTP al mock-api), questi tool contengono i dati direttamente in-memory e simulano la latenza con `asyncio.sleep`.

---

## Mock Data Store

### `ORDERS`

```python
ORDERS: dict[str, dict]
```

Dizionario `order_id → dati ordine`. Ogni entry corrisponde a uno scenario di test preciso.

| Order ID | Scenario | Status | Importo | Giorni dalla consegna |
|---|---|---|---|---|
| `ORD-REFUND-OK` | Happy flow | `delivered` | €299.00 | 6 |
| `ORD-REFUND-PENALTY` | Penale 25% | `delivered` | €1899.00 | 82 |
| `ORD-REFUND-PROC` | Stop step 1 | `processing` | €59.99 | `None` |
| `ORD-REFUND-FAIL` | Gateway error | `delivered` | €189.00 | 4 |
| `ORD-REFUND-GHOST` | Non trovato | — | — | — |

`ORD-REFUND-GHOST` **non esiste** nel dizionario — la sua assenza è il meccanismo che attiva lo scenario "non trovato".

Struttura di ogni record:

```python
{
    "customer_id": str,            # es. "C001"
    "customer_name": str,
    "product": str,
    "amount": float,               # importo in EUR
    "status": str,                 # "delivered" | "processing" | "shipped"
    "order_date": str,             # ISO date
    "delivered_date": str | None,  # None se non ancora consegnato
    "days_since_delivery": int | None  # None se non consegnato
}
```

---

## Helper: `_get_penalty`

```python
def _get_penalty(days: int) -> tuple[int, str]
```

Applica la policy di rimborso in base ai giorni trascorsi dalla consegna.

**Ritorna:** `(percentuale_penale: int, descrizione_policy: str)`

| Intervallo | Penale | Policy |
|---|---|---|
| 0–30 giorni | 0% | Reso gratuito entro 30 giorni dalla consegna |
| 31–60 giorni | 15% | Penale del 15% per resi tra 31 e 60 giorni |
| >60 giorni | 25% | Penale del 25% per resi oltre i 60 giorni |

---

## Tool 1: `check_order_status`

```python
@tool
async def check_order_status(order_id: str) -> dict
```

Verifica l'esistenza di un ordine e la sua eleggibilità al rimborso.

**Parametri:**

| Parametro | Tipo | Descrizione |
|---|---|---|
| `order_id` | `str` | ID ordine (es. `"ORD-REFUND-OK"`) |

**Latenza simulata:** 100–300ms

**Logica:**
1. Se `order_id not in ORDERS` → ritorna `found=false` con errore
2. Se `order["status"] != "delivered"` → ritorna `eligible_for_refund=false`
3. Altrimenti → ritorna tutti i dati utili per i step successivi

**Risposta — ordine trovato e idoneo:**

```json
{
  "found": true,
  "order_id": "ORD-REFUND-OK",
  "customer_id": "C001",
  "customer_name": "Marco Rossi",
  "product": "Smartwatch Pro X",
  "amount": 299.00,
  "status": "delivered",
  "order_date": "2025-02-20",
  "delivered_date": "2025-02-25",
  "days_since_delivery": 6,
  "eligible_for_refund": true,
  "reason": "Ordine consegnato: rimborso applicabile, procedere con il calcolo dell'importo"
}
```

**Risposta — ordine non trovato:**

```json
{
  "found": false,
  "order_id": "ORD-REFUND-GHOST",
  "eligible_for_refund": false,
  "reason": "Ordine ORD-REFUND-GHOST non trovato nel sistema. Verificare l'ID e riprovare."
}
```

**Risposta — ordine non idoneo (es. in processing):**

```json
{
  "found": true,
  "order_id": "ORD-REFUND-PROC",
  "status": "processing",
  "days_since_delivery": null,
  "eligible_for_refund": false,
  "reason": "Ordine in stato 'processing': rimborso non applicabile in questa fase"
}
```

**Utilizzo nell'agente:** **PRIMO STEP OBBLIGATORIO**. Il system prompt istruisce l'agente a fermarsi se `found=false` o `eligible_for_refund=false`. Qualunque risposta negativa determina uno **stop early** con 0 o 1 tool chiamati.

---

## Tool 2: `calculate_refund_amount`

```python
@tool
async def calculate_refund_amount(
    order_id: str,
    original_amount: float,
    days_since_delivery: int,
) -> dict
```

Calcola l'importo del rimborso applicando la policy penali.

**Parametri:**

| Parametro | Tipo | Descrizione |
|---|---|---|
| `order_id` | `str` | ID ordine |
| `original_amount` | `float` | Importo originale in EUR (preso dal risultato del tool 1) |
| `days_since_delivery` | `int` | Giorni dalla consegna (preso dal risultato del tool 1) |

**Latenza simulata:** 50–200ms

**Logica:**

```python
penalty_pct, policy = _get_penalty(days_since_delivery)
penalty_amount = round(original_amount * penalty_pct / 100, 2)
refund_amount = round(original_amount - penalty_amount, 2)
```

**Risposta — esempio con 25% penale:**

```json
{
  "order_id": "ORD-REFUND-PENALTY",
  "original_amount": 1899.00,
  "days_since_delivery": 82,
  "penalty_pct": 25,
  "penalty_amount": 474.75,
  "refund_amount": 1424.25,
  "policy_applied": "Penale del 25% per resi oltre i 60 giorni",
  "full_refund": false
}
```

**Risposta — esempio con 0% penale:**

```json
{
  "order_id": "ORD-REFUND-OK",
  "original_amount": 299.00,
  "days_since_delivery": 6,
  "penalty_pct": 0,
  "penalty_amount": 0.00,
  "refund_amount": 299.00,
  "policy_applied": "Reso gratuito entro 30 giorni dalla consegna",
  "full_refund": true
}
```

**Nota sul design:** i parametri `original_amount` e `days_since_delivery` vengono passati dall'agente che li ha recuperati dalla risposta del tool 1. Questo è il pattern di **chaining implicito** in cui i risultati di un tool diventano input del successivo — mediato dal ragionamento del LLM.

**Utilizzo nell'agente:** SECONDO STEP, eseguito SOLO se il tool 1 ha confermato l'eleggibilità.

---

## Tool 3: `process_refund_payment`

```python
@tool
async def process_refund_payment(
    order_id: str,
    customer_id: str,
    refund_amount: float,
) -> dict
```

Invia la richiesta di rimborso al gateway di pagamento (simulato).

**Parametri:**

| Parametro | Tipo | Descrizione |
|---|---|---|
| `order_id` | `str` | ID ordine |
| `customer_id` | `str` | ID cliente (dal tool 1) |
| `refund_amount` | `float` | Importo da rimborsare (dal tool 2) |

**Latenza simulata:** 200–500ms (la più alta — simula una transazione finanziaria)

**Logica:**
- Per `ORD-REFUND-FAIL` → ritorna `success=false` con `GATEWAY_TIMEOUT` (scenario unhappy al terzo step)
- Per tutti gli altri order_id → genera un `transaction_id` random e ritorna successo

**Risposta — successo:**

```json
{
  "success": true,
  "order_id": "ORD-REFUND-OK",
  "customer_id": "C001",
  "transaction_id": "TXN-OK-382941",
  "refund_amount": 299.00,
  "currency": "EUR",
  "estimated_days": 4,
  "message": "Rimborso di €299.00 approvato e inviato al circuito di pagamento. Accredito previsto entro 4 giorni lavorativi."
}
```

**Risposta — gateway failure (ORD-REFUND-FAIL):**

```json
{
  "success": false,
  "order_id": "ORD-REFUND-FAIL",
  "error_code": "GATEWAY_TIMEOUT",
  "error": "Il gateway di pagamento non ha risposto entro il timeout di 30 secondi. Il rimborso non è stato processato. Riprovare tra 5 minuti."
}
```

**Utilizzo nell'agente:** TERZO STEP, eseguito SOLO dopo il calcolo del rimborso. In caso di `success=false`, l'agente comunica l'errore all'utente senza ulteriori tool call.

---

## Lista `ALL_TOOLS`

```python
ALL_TOOLS = [check_order_status, calculate_refund_amount, process_refund_payment]
```

L'ordine riflette la sequenza logica di esecuzione. Claude legge le docstring di ogni tool per capire **quando** usarle:

- `check_order_status`: docstring dice "PRIMO STEP OBBLIGATORIO"
- `calculate_refund_amount`: docstring dice "Chiamare SOLO dopo aver verificato l'eleggibilità"
- `process_refund_payment`: docstring dice "Chiamare SOLO come ultimo step, dopo calculate_refund_amount"

Questa tecnica di istruire il modello via docstring è complementare al system prompt e rinforza il comportamento di task decomposition.

---

## Gestione degli errori

A differenza dei tool in `agent-service/tools.py` (che catturano eccezioni HTTP), questi tool non hanno chiamate di rete. Gli "errori" sono **stati attesi** modellati come campi nel risultato:

| Tool | Condizione di errore | Segnale per l'agente |
|---|---|---|
| `check_order_status` | `found=false` | Campo `reason` con messaggio leggibile |
| `check_order_status` | `eligible_for_refund=false` | Campo `reason` con motivazione |
| `process_refund_payment` | `success=false` | Campi `error_code` e `error` con dettagli tecnici |

`calculate_refund_amount` non ha stati di errore — ritorna sempre un risultato numerico valido dato qualsiasi input.

---

## Scenari e flusso atteso

| Scenario | check | calculate | process | Esito |
|---|---|---|---|---|
| `ORD-REFUND-OK` | ✓ eligible | 0% penale | ✓ TXN generato | success=true |
| `ORD-REFUND-PENALTY` | ✓ eligible | 25% penale | ✓ TXN generato | success=true (parziale) |
| `ORD-REFUND-PROC` | ✗ not eligible | — saltato — | — saltato — | success=false |
| `ORD-REFUND-GHOST` | ✗ not found | — saltato — | — saltato — | success=false |
| `ORD-REFUND-FAIL` | ✓ eligible | 0% penale | ✗ gateway error | success=false |
