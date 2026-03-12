# Refund Agent — Scenari di Test

## 1. Architettura del servizio

Il `refund-agent` è il **Pattern 2 — Task Decomposition** del progetto Agentic Microservice Sample.

L'agente riceve un obiettivo ad alto livello (`"Rimborsa l'ordine X"`) e lo scompone **autonomamente** in sotto-task sequenziali, decidendo a ogni step se proseguire o fermarsi in base ai risultati ottenuti.

**Stack tecnologico:**
- Modello LLM: Claude (via `langchain_anthropic.ChatAnthropic`)
- Orchestrazione: LangChain tool-calling loop (max 10 iterazioni)
- Transport: Server-Sent Events (SSE) per lo streaming in tempo reale
- Mock dati: dizionario `ORDERS` embedded in `tools.py` — nessuna dipendenza HTTP esterna

**File principali:**

| File | Ruolo |
|------|-------|
| `agent.py` | Agentic loop, SSE streaming, retry strategy |
| `tools.py` | 3 tool LangChain + mock data `ORDERS` |
| `config.py` | Configurazione modello e API key |

---

## 2. Tool AI: configurazione e utilizzo

### 2.1 Modello e parametri

| Parametro | Valore |
|-----------|--------|
| Modello | `claude-opus-4-6` (da `config.py`, `AGENT_MODEL`) |
| Temperature | `0` (deterministico) |
| Max iterazioni loop | `10` |
| Retry su 529 overload | Fino a 5 tentativi con backoff esponenziale |

### 2.2 Tool LangChain registrati

I tre tool sono decorati con `@tool` di LangChain e registrati via `llm.bind_tools(ALL_TOOLS)`:

| Tool | Funzione Python | Sotto-task |
|------|-----------------|------------|
| `check_order_status` | `check_order_status(order_id)` | Verifica Eleggibilità |
| `calculate_refund_amount` | `calculate_refund_amount(order_id, original_amount, days_since_delivery)` | Calcolo Rimborso |
| `process_refund_payment` | `process_refund_payment(order_id, customer_id, refund_amount)` | Elaborazione Pagamento |

Tutti e tre i tool sono asincroni (`async def`) e simulano latenza di rete tramite `asyncio.sleep()`.

### 2.3 Pattern di esecuzione (Task Decomposition)

La sequenza dei tre sotto-task **non è hardcodata in Python**. Il modello LLM legge il `SYSTEM_PROMPT` definito in `agent.py` e pianifica autonomamente l'ordine di esecuzione dei tool. Il prompt descrive esplicitamente i tre sotto-task con le relative precondizioni e decisioni da prendere:

- **SOTTO-TASK 1** (`check_order_status`): verificare esistenza e stato `delivered`; se fallisce, STOP.
- **SOTTO-TASK 2** (`calculate_refund_amount`): eseguire SOLO se il sotto-task 1 ha avuto esito positivo.
- **SOTTO-TASK 3** (`process_refund_payment`): eseguire SOLO dopo aver calcolato l'importo.

Il modello decide a ogni iterazione se chiamare un tool o produrre la risposta finale JSON. Questo è il cuore del pattern Task Decomposition: il LLM ragiona sul contesto accumulato nei messaggi e adatta il piano.

### 2.4 Policy di rimborso

La policy è implementata nella funzione `_get_penalty(days)` in `tools.py`:

| Giorni dalla consegna | Penale | Descrizione policy |
|-----------------------|--------|--------------------|
| 0 — 30 giorni | 0% | Reso gratuito entro 30 giorni dalla consegna |
| 31 — 60 giorni | 15% | Penale del 15% per resi tra 31 e 60 giorni |
| Oltre 60 giorni | 25% | Penale del 25% per resi oltre i 60 giorni |

Calcolo: `penalty_amount = round(original_amount * penalty_pct / 100, 2)` e `refund_amount = round(original_amount - penalty_amount, 2)`.

### 2.5 Retry strategy

Il metodo `_invoke_with_retry` in `agent.py` gestisce gli errori di sovraccarico API:

- Intercetta `anthropic.InternalServerError` con `status_code == 529`
- Max 5 tentativi (`max_retries=5`)
- Backoff esponenziale: `delay = base_delay * (2 ** attempt)` con `base_delay=2.0`
- Ritardi: 2s, 4s, 8s, 16s prima del quinto e ultimo tentativo; il quinto tentativo viene eseguito immediatamente (senza sleep) perché `attempt < max_retries - 1` è False, e se fallisce rilancia l'eccezione

### 2.6 SSE events emessi

Il metodo `run_stream()` produce i seguenti tipi di eventi SSE in ordine:

| Tipo evento | Momento di emissione | Campi chiave |
|-------------|----------------------|--------------|
| `start` | Inizio elaborazione | `order_id` |
| `thinking` | Prima di ogni chiamata LLM | `iteration` |
| `reasoning` | Quando il LLM produce testo di pianificazione *(condizionale: emesso solo se il LLM genera testo prima di un tool call — non garantito a ogni iterazione)* | `text`, `iteration` |
| `tool_start` | Prima dell'esecuzione di un tool | `tool`, `args`, `iteration` |
| `tool_done` | Dopo l'esecuzione di un tool | `tool`, `result` (max 600 caratteri), `iteration` |
| `complete` | Fine dell'agentic loop | `result`, `elapsed_ms`, `success` |

L'evento `reasoning` è particolarmente rilevante per l'UI: trasporta il testo di pianificazione che il LLM produce prima di chiamare un tool, rendendo visibile il processo decisionale dell'agente in tempo reale.

---

## 3. Come funziona l'agentic loop (Task Decomposition)

```
Cliente → GET /refund/stream?order_id=ORD-XXXX
             │
             ▼
  [SSE: start]
             │
             ▼
  ITERAZIONE 1
  [SSE: thinking]
  LLM riceve SYSTEM_PROMPT + "Rimborsa l'ordine ORD-XXXX"
  LLM pianifica: "Prima devo verificare lo stato dell'ordine"
  [SSE: reasoning]  ← testo di pianificazione visibile
  LLM chiama check_order_status
  [SSE: tool_start]
  Tool eseguito (mock ORDERS dict)
  [SSE: tool_done]   ← risultato del tool
             │
             ▼
  ITERAZIONE 2 (se step 1 OK)
  [SSE: thinking]
  LLM ragiona sul risultato: "Ordine eleggibile, calcolo la penale"
  [SSE: reasoning]
  LLM chiama calculate_refund_amount
  [SSE: tool_start]
  [SSE: tool_done]
             │
             ▼
  ITERAZIONE 3 (se step 2 OK)
  [SSE: thinking]
  LLM ragiona: "Importo calcolato, processo il pagamento"
  [SSE: reasoning]
  LLM chiama process_refund_payment
  [SSE: tool_start]
  [SSE: tool_done]
             │
             ▼
  ITERAZIONE FINALE
  [SSE: thinking]
  LLM produce il JSON finale (nessun tool_call)
  [SSE: reasoning]  ← JSON finale del modello
  Loop termina (no tool_calls)
             │
             ▼
  [SSE: complete]  ← result, elapsed_ms, success
```

Il loop si interrompe anticipatamente se il LLM decide (leggendo il risultato del tool) di non chiamare altri tool. Questa è la decisione autonoma che distingue il Task Decomposition da un'esecuzione hardcodata.

---

## 4. Scenari di test

---

### ORD-REFUND-OK — Happy flow (rimborso integrale)

| Campo | Valore |
|-------|--------|
| **Trigger** | `curl -N "http://localhost:8002/refund/stream?order_id=ORD-REFUND-OK"` |
| **Tool AI coinvolti** | `check_order_status` ✓ → `calculate_refund_amount` ✓ → `process_refund_payment` ✓ |
| **Mock data usato** | `customer_name`: "Marco Rossi", `product`: "Smartwatch Pro X", `amount`: 299.00, `status`: "delivered", `days_since_delivery`: 6 |
| **API endpoint chiamati** | N/A — il mock è embedded nel dizionario `ORDERS` in `tools.py`. Nessuna dipendenza HTTP esterna. |

**Flusso LLM (step-by-step):**

1. LLM legge `SYSTEM_PROMPT` e la richiesta `"Rimborsa l'ordine: ORD-REFUND-OK"`.
2. Pianifica: "Verifico prima lo stato dell'ordine" → chiama `check_order_status("ORD-REFUND-OK")`.
3. Tool ritorna `found=true`, `status="delivered"`, `days_since_delivery=6`, `eligible_for_refund=true`.
4. LLM decide: "Ordine eleggibile, procedo con il calcolo" → chiama `calculate_refund_amount("ORD-REFUND-OK", 299.00, 6)`.
5. Tool applica `_get_penalty(6)` → penale 0%, `refund_amount=299.00`.
6. LLM decide: "Importo calcolato, processo il pagamento" → chiama `process_refund_payment("ORD-REFUND-OK", "C001", 299.00)`.
7. Tool genera `TXN-RFOK-XXXXXX` e stima 3-5 giorni lavorativi.
8. LLM produce il JSON finale con tutti i campi compilati.

**SSE events emessi:**

```
data: {"type": "start", "order_id": "ORD-REFUND-OK"}
data: {"type": "thinking", "iteration": 1}
data: {"type": "reasoning", "text": "Verifico lo stato dell'ordine ORD-REFUND-OK...", "iteration": 1}
data: {"type": "tool_start", "tool": "check_order_status", "args": {"order_id": "ORD-REFUND-OK"}, "iteration": 1}
data: {"type": "tool_done", "tool": "check_order_status", "result": "...", "iteration": 1}
data: {"type": "thinking", "iteration": 2}
data: {"type": "reasoning", "text": "Ordine eleggibile. Calcolo il rimborso...", "iteration": 2}
data: {"type": "tool_start", "tool": "calculate_refund_amount", "args": {...}, "iteration": 2}
data: {"type": "tool_done", "tool": "calculate_refund_amount", "result": "...", "iteration": 2}
data: {"type": "thinking", "iteration": 3}
data: {"type": "reasoning", "text": "Rimborso calcolato. Processo il pagamento...", "iteration": 3}
data: {"type": "tool_start", "tool": "process_refund_payment", "args": {...}, "iteration": 3}
data: {"type": "tool_done", "tool": "process_refund_payment", "result": "...", "iteration": 3}
data: {"type": "thinking", "iteration": 4}
data: {"type": "reasoning", "text": "{...JSON finale...}", "iteration": 4}
data: {"type": "complete", "result": {...}, "elapsed_ms": ..., "success": true}
```

**Risultato atteso:**

```json
{
  "order_id": "ORD-REFUND-OK",
  "success": true,
  "result": {
    "customer": "Marco Rossi",
    "product": "Smartwatch Pro X",
    "original_amount": 299.00,
    "penalty_pct": 0,
    "penalty_amount": 0.00,
    "refund_amount": 299.00,
    "transaction_id": "TXN-R-OK-XXXXXX",
    "estimated_days": 3,
    "policy_applied": "Reso gratuito entro 30 giorni dalla consegna"
  },
  "message": "...",
  "execution": {
    "tasks_completed": ["Verifica Eleggibilità", "Calcolo Rimborso", "Elaborazione Pagamento"],
    "tasks_skipped": [],
    "stopped_early": false,
    "stop_reason": null
  }
}
```

> Nota: `"message"` è una stringa in italiano generata dal LLM che spiega l'esito al cliente — il valore è non deterministico.

**Pattern dimostrato:** Tutti e 3 i sotto-task completati con successo. Il LLM pianifica e attraversa l'intero flusso senza interruzioni. Dimostra che la Task Decomposition produce una catena completa quando ogni step conferma l'eleggibilità al successivo.

---

### ORD-REFUND-PENALTY — Penale 25% (rimborso parziale)

| Campo | Valore |
|-------|--------|
| **Trigger** | `curl -N "http://localhost:8002/refund/stream?order_id=ORD-REFUND-PENALTY"` |
| **Tool AI coinvolti** | `check_order_status` ✓ → `calculate_refund_amount` ✓ → `process_refund_payment` ✓ |
| **Mock data usato** | `customer_name`: "Luca Ferrari", `product`: "Laptop Gaming 4K", `amount`: 1899.00, `status`: "delivered", `days_since_delivery`: 82 |
| **API endpoint chiamati** | N/A — il mock è embedded nel dizionario `ORDERS` in `tools.py`. Nessuna dipendenza HTTP esterna. |

**Flusso LLM (step-by-step):**

1. LLM pianifica: "Verifico eleggibilità" → chiama `check_order_status("ORD-REFUND-PENALTY")`.
2. Tool ritorna `found=true`, `status="delivered"`, `days_since_delivery=82`, `eligible_for_refund=true`.
3. LLM nota i 82 giorni e procede: "Ordine eleggibile, ma sarà applicata una penale" → chiama `calculate_refund_amount("ORD-REFUND-PENALTY", 1899.00, 82)`.
4. Tool applica `_get_penalty(82)` → 82 > 60 → penale 25%. Calcoli: `penalty_amount = round(1899.00 * 25 / 100, 2) = 474.75`, `refund_amount = round(1899.00 - 474.75, 2) = 1424.25`.
5. LLM decide: "Importo calcolato con penale, processo il pagamento" → chiama `process_refund_payment("ORD-REFUND-PENALTY", "C003", 1424.25)`.
6. Tool processa correttamente (non è `ORD-REFUND-FAIL`) e genera TXN.
7. LLM produce JSON finale con la penale esplicitata.

**SSE events emessi:**

```
data: {"type": "start", "order_id": "ORD-REFUND-PENALTY"}
data: {"type": "thinking", "iteration": 1}
data: {"type": "reasoning", "text": "Verifico lo stato dell'ordine...", "iteration": 1}
data: {"type": "tool_start", "tool": "check_order_status", "args": {"order_id": "ORD-REFUND-PENALTY"}, "iteration": 1}
data: {"type": "tool_done", "tool": "check_order_status", "result": "...", "iteration": 1}
data: {"type": "thinking", "iteration": 2}
data: {"type": "reasoning", "text": "82 giorni dalla consegna. Applico la policy penali...", "iteration": 2}
data: {"type": "tool_start", "tool": "calculate_refund_amount", "args": {"order_id": "ORD-REFUND-PENALTY", "original_amount": 1899.0, "days_since_delivery": 82}, "iteration": 2}
data: {"type": "tool_done", "tool": "calculate_refund_amount", "result": "...", "iteration": 2}
data: {"type": "thinking", "iteration": 3}
data: {"type": "reasoning", "text": "Penale applicata. Processo il rimborso parziale...", "iteration": 3}
data: {"type": "tool_start", "tool": "process_refund_payment", "args": {...}, "iteration": 3}
data: {"type": "tool_done", "tool": "process_refund_payment", "result": "...", "iteration": 3}
data: {"type": "thinking", "iteration": 4}
data: {"type": "reasoning", "text": "{...JSON finale...}", "iteration": 4}
data: {"type": "complete", "result": {...}, "elapsed_ms": ..., "success": true}
```

**Risultato atteso:**

```json
{
  "order_id": "ORD-REFUND-PENALTY",
  "success": true,
  "result": {
    "customer": "Luca Ferrari",
    "product": "Laptop Gaming 4K",
    "original_amount": 1899.00,
    "penalty_pct": 25,
    "penalty_amount": 474.75,
    "refund_amount": 1424.25,
    "transaction_id": "TXN-ALTY-XXXXXX",
    "estimated_days": 4,
    "policy_applied": "Penale del 25% per resi oltre i 60 giorni"
  },
  "message": "...",
  "execution": {
    "tasks_completed": ["Verifica Eleggibilità", "Calcolo Rimborso", "Elaborazione Pagamento"],
    "tasks_skipped": [],
    "stopped_early": false,
    "stop_reason": null
  }
}
```

> Nota: `"message"` è una stringa in italiano generata dal LLM che spiega l'esito al cliente — il valore è non deterministico.

**Pattern dimostrato:** Il flusso completa tutti e 3 i sotto-task ma applica la policy penali in base ai dati reali dell'ordine (82 giorni > 60 giorni). Dimostra che il LLM passa correttamente i valori numerici tra step e che il calcolo penale è deterministico e tracciato nel JSON finale.

---

### ORD-REFUND-PROC — Stop step 1 (ordine in processing)

| Campo | Valore |
|-------|--------|
| **Trigger** | `curl -N "http://localhost:8002/refund/stream?order_id=ORD-REFUND-PROC"` |
| **Tool AI coinvolti** | `check_order_status` ✗ → STOP (step 2 e 3 non eseguiti) |
| **Mock data usato** | `customer_name`: "Giulia Bianchi", `product`: "Cuffie Bluetooth", `amount`: 59.99, `status`: "processing", `delivered_date`: null, `days_since_delivery`: null |
| **API endpoint chiamati** | N/A — il mock è embedded nel dizionario `ORDERS` in `tools.py`. Nessuna dipendenza HTTP esterna. |

**Flusso LLM (step-by-step):**

1. LLM pianifica: "Verifico eleggibilità" → chiama `check_order_status("ORD-REFUND-PROC")`.
2. Tool trova l'ordine nel dict (`found=true`) ma `status="processing"`, quindi `eligible_for_refund=false`.
3. Tool ritorna `reason`: `"Ordine in stato 'processing': rimborso non applicabile in questa fase"`.
4. LLM legge il risultato e decide: "L'ordine non è stato ancora consegnato, non posso procedere con il rimborso" → NON chiama altri tool.
5. LLM produce direttamente il JSON finale con `stopped_early=true` e `stop_reason` descrittivo.

**SSE events emessi:**

```
data: {"type": "start", "order_id": "ORD-REFUND-PROC"}
data: {"type": "thinking", "iteration": 1}
data: {"type": "reasoning", "text": "Verifico lo stato dell'ordine ORD-REFUND-PROC...", "iteration": 1}
data: {"type": "tool_start", "tool": "check_order_status", "args": {"order_id": "ORD-REFUND-PROC"}, "iteration": 1}
data: {"type": "tool_done", "tool": "check_order_status", "result": "{'found': True, 'status': 'processing', 'eligible_for_refund': False, ...}", "iteration": 1}
data: {"type": "thinking", "iteration": 2}
data: {"type": "reasoning", "text": "{...JSON finale con stopped_early=true...}", "iteration": 2}
data: {"type": "complete", "result": {...}, "elapsed_ms": ..., "success": false}
```

Nota: non vengono emessi eventi `tool_start`/`tool_done` per `calculate_refund_amount` e `process_refund_payment`, in quanto il LLM ha deciso di fermarsi dopo il risultato negativo del primo tool.

**Risultato atteso:**

```json
{
  "order_id": "ORD-REFUND-PROC",
  "success": false,
  "result": {
    "customer": "Giulia Bianchi",
    "product": "Cuffie Bluetooth",
    "original_amount": 59.99,
    "penalty_pct": null,
    "penalty_amount": null,
    "refund_amount": null,
    "transaction_id": null,
    "estimated_days": null,
    "policy_applied": null
  },
  "message": "...",
  "execution": {
    "tasks_completed": ["Verifica Eleggibilità"],
    "tasks_skipped": ["Calcolo Rimborso", "Elaborazione Pagamento"],
    "stopped_early": true,
    "stop_reason": "Ordine in stato 'processing': rimborso non applicabile in questa fase"
  }
}
```

> Nota: `"message"` è una stringa in italiano generata dal LLM che spiega l'esito al cliente — il valore è non deterministico.
>
> Nota: `"tasks_completed": ["Verifica Eleggibilità"]` indica che il task è stato **eseguito** (non che abbia avuto esito positivo ai fini del rimborso).

**Pattern dimostrato:** Il LLM interpreta il risultato del primo tool e decide autonomamente di interrompere il flusso. Nessun tool successivo viene invocato. Questo è il cuore del Task Decomposition: l'agente non segue una sequenza cieca ma ragiona sull'output di ogni step prima di procedere.

---

### ORD-REFUND-GHOST — Stop step 1 (ordine non trovato)

| Campo | Valore |
|-------|--------|
| **Trigger** | `curl -N "http://localhost:8002/refund/stream?order_id=ORD-REFUND-GHOST"` |
| **Tool AI coinvolti** | `check_order_status` ✗ → STOP (ordine assente nel dict `ORDERS`) |
| **Mock data usato** | `ORD-REFUND-GHOST` NON è presente nel dizionario `ORDERS` in `tools.py`. Il tool risponde con `found=false`. |
| **API endpoint chiamati** | N/A — il mock è embedded nel dizionario `ORDERS` in `tools.py`. Nessuna dipendenza HTTP esterna. |

**Flusso LLM (step-by-step):**

1. LLM pianifica: "Verifico eleggibilità" → chiama `check_order_status("ORD-REFUND-GHOST")`.
2. Il tool esegue `if order_id not in ORDERS` → ritorna `found=false`, `eligible_for_refund=false`, `reason`: `"Ordine ORD-REFUND-GHOST non trovato nel sistema. Verificare l'ID e riprovare."`.
3. LLM legge il risultato: "L'ordine non esiste nel sistema, impossibile procedere" → NON chiama altri tool.
4. LLM produce direttamente il JSON finale con `stopped_early=true`.

**SSE events emessi:**

```
data: {"type": "start", "order_id": "ORD-REFUND-GHOST"}
data: {"type": "thinking", "iteration": 1}
data: {"type": "reasoning", "text": "Verifico lo stato dell'ordine ORD-REFUND-GHOST...", "iteration": 1}
data: {"type": "tool_start", "tool": "check_order_status", "args": {"order_id": "ORD-REFUND-GHOST"}, "iteration": 1}
data: {"type": "tool_done", "tool": "check_order_status", "result": "{'found': False, 'eligible_for_refund': False, 'reason': 'Ordine ORD-REFUND-GHOST non trovato...}'", "iteration": 1}
data: {"type": "thinking", "iteration": 2}
data: {"type": "reasoning", "text": "{...JSON finale con stopped_early=true...}", "iteration": 2}
data: {"type": "complete", "result": {...}, "elapsed_ms": ..., "success": false}
```

**Risultato atteso:**

```json
{
  "order_id": "ORD-REFUND-GHOST",
  "success": false,
  "result": {
    "customer": null,
    "product": null,
    "original_amount": null,
    "penalty_pct": null,
    "penalty_amount": null,
    "refund_amount": null,
    "transaction_id": null,
    "estimated_days": null,
    "policy_applied": null
  },
  "message": "...",
  "execution": {
    "tasks_completed": ["Verifica Eleggibilità"],
    "tasks_skipped": ["Calcolo Rimborso", "Elaborazione Pagamento"],
    "stopped_early": true,
    "stop_reason": "Ordine ORD-REFUND-GHOST non trovato nel sistema. Verificare l'ID e riprovare."
  }
}
```

> Nota: `"message"` è una stringa in italiano generata dal LLM che spiega l'esito al cliente — il valore è non deterministico.
>
> Nota: `"tasks_completed": ["Verifica Eleggibilità"]` indica che il task è stato **eseguito** (non che abbia avuto esito positivo ai fini del rimborso).

**Pattern dimostrato:** Caso limite di input invalido. Il tool `check_order_status` gestisce il caso `not in ORDERS` restituendo `found=false` anziché sollevare un'eccezione. Il LLM interpreta questo come un segnale di stop definitivo e non tenta di procedere con dati assenti. Dimostra la robustezza del piano agente in presenza di ID ordine inesistenti.

---

### ORD-REFUND-FAIL — Errore step 3 (gateway timeout)

| Campo | Valore |
|-------|--------|
| **Trigger** | `curl -N "http://localhost:8002/refund/stream?order_id=ORD-REFUND-FAIL"` |
| **Tool AI coinvolti** | `check_order_status` ✓ → `calculate_refund_amount` ✓ → `process_refund_payment` ✗ |
| **Mock data usato** | `customer_name`: "Marco Rossi", `product`: "Auricolari Wireless Elite", `amount`: 189.00, `status`: "delivered", `days_since_delivery`: 4 |
| **API endpoint chiamati** | N/A — il mock è embedded nel dizionario `ORDERS` in `tools.py`. Nessuna dipendenza HTTP esterna. |

**Flusso LLM (step-by-step):**

1. LLM pianifica: "Verifico eleggibilità" → chiama `check_order_status("ORD-REFUND-FAIL")`.
2. Tool ritorna `found=true`, `status="delivered"`, `days_since_delivery=4`, `eligible_for_refund=true`.
3. LLM decide: "Ordine eleggibile, calcolo il rimborso" → chiama `calculate_refund_amount("ORD-REFUND-FAIL", 189.00, 4)`.
4. Tool applica `_get_penalty(4)` → 4 ≤ 30 → penale 0%, `refund_amount=189.00`.
5. LLM decide: "Importo calcolato, processo il pagamento" → chiama `process_refund_payment("ORD-REFUND-FAIL", "C001", 189.00)`.
6. Il tool rileva `order_id == "ORD-REFUND-FAIL"` e ritorna `success=false`, `error_code="GATEWAY_TIMEOUT"`, con messaggio: `"Il gateway di pagamento non ha risposto entro il timeout di 30 secondi. Il rimborso non è stato processato. Riprovare tra 5 minuti."`.
7. LLM legge l'errore del gateway e produce il JSON finale con `success=false` e dettagli tecnici dell'errore.

**SSE events emessi:**

```
data: {"type": "start", "order_id": "ORD-REFUND-FAIL"}
data: {"type": "thinking", "iteration": 1}
data: {"type": "reasoning", "text": "Verifico lo stato dell'ordine ORD-REFUND-FAIL...", "iteration": 1}
data: {"type": "tool_start", "tool": "check_order_status", "args": {"order_id": "ORD-REFUND-FAIL"}, "iteration": 1}
data: {"type": "tool_done", "tool": "check_order_status", "result": "...", "iteration": 1}
data: {"type": "thinking", "iteration": 2}
data: {"type": "reasoning", "text": "Ordine eleggibile. Calcolo il rimborso...", "iteration": 2}
data: {"type": "tool_start", "tool": "calculate_refund_amount", "args": {"order_id": "ORD-REFUND-FAIL", "original_amount": 189.0, "days_since_delivery": 4}, "iteration": 2}
data: {"type": "tool_done", "tool": "calculate_refund_amount", "result": "...", "iteration": 2}
data: {"type": "thinking", "iteration": 3}
data: {"type": "reasoning", "text": "Importo calcolato: €189.00. Processo il pagamento...", "iteration": 3}
data: {"type": "tool_start", "tool": "process_refund_payment", "args": {"order_id": "ORD-REFUND-FAIL", "customer_id": "C001", "refund_amount": 189.0}, "iteration": 3}
data: {"type": "tool_done", "tool": "process_refund_payment", "result": "{'success': False, 'error_code': 'GATEWAY_TIMEOUT', ...}", "iteration": 3}
data: {"type": "thinking", "iteration": 4}
data: {"type": "reasoning", "text": "{...JSON finale con success=false e dettagli errore...}", "iteration": 4}
data: {"type": "complete", "result": {...}, "elapsed_ms": ..., "success": false}
```

**Risultato atteso:**

```json
{
  "order_id": "ORD-REFUND-FAIL",
  "success": false,
  "result": {
    "customer": "Marco Rossi",
    "product": "Auricolari Wireless Elite",
    "original_amount": 189.00,
    "penalty_pct": 0,
    "penalty_amount": 0.00,
    "refund_amount": 189.00,
    "transaction_id": null,
    "estimated_days": null,
    "policy_applied": "Reso gratuito entro 30 giorni dalla consegna"
  },
  "message": "...",
  "execution": {
    "tasks_completed": ["Verifica Eleggibilità", "Calcolo Rimborso"],
    "tasks_skipped": [],
    "stopped_early": false,
    "stop_reason": "Errore gateway: GATEWAY_TIMEOUT — Il rimborso non è stato processato. Riprovare tra 5 minuti."
  }
}
```

> Nota: `"message"` è una stringa in italiano generata dal LLM che spiega l'esito al cliente — il valore è non deterministico.

**Pattern dimostrato:** L'agente ha eseguito tutti e 3 i sotto-task pianificati, ma il terzo ha prodotto un errore tecnico (`GATEWAY_TIMEOUT`). A differenza degli scenari `PROC` e `GHOST`, qui non c'è stato uno stop anticipato per ineleggibilità: il flusso è arrivato fino in fondo ma l'esito finale è `success=false`. Dimostra la gestione degli errori al terzo step e la capacità del LLM di distinguere tra "ordine non processabile" e "ordine processabile ma con fallimento tecnico".

---

## Note generali sui test

- **Transaction ID non deterministico**: nei casi di successo del gateway, il `transaction_id` include un suffisso numerico casuale (`random.randint(100000, 999999)`). Il test deve verificare il formato `TXN-XXXX-NNNNNN`, non il valore esatto.
- **Estimated days non deterministico**: i giorni stimati per l'accredito sono `random.randint(3, 5)`. Il test deve verificare che il valore sia nell'intervallo [3, 5].
- **Testo reasoning non deterministico**: il testo degli eventi `reasoning` è generato dal LLM e varia tra esecuzioni. I test di integrazione devono verificare la struttura degli eventi SSE, non il contenuto testuale del reasoning.
- **Latenza simulata**: ogni tool introduce un ritardo casuale tramite `asyncio.sleep()`. I test di performance devono tenere conto di questa latenza simulata nei tempi attesi.
