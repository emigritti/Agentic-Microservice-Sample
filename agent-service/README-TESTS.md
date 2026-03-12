# Customer Profile Agent — Scenari di Test

## 1. Architettura del servizio

L'`agent-service` implementa il pattern **P.1 — Parallel Tool Execution**: costruisce un profilo cliente completo interrogando in parallelo più microservizi tramite `asyncio.gather`.

Il servizio è composto da tre moduli principali:

| File | Responsabilità |
|------|----------------|
| `agent.py` | Orchestratore LangChain: agentic loop, retry strategy, SSE streaming |
| `tools.py` | Definizioni dei 6 `@tool` LangChain; ogni tool è una chiamata HTTP verso il mock-api |
| `config.py` | Configurazione via `pydantic_settings`; variabili: `ANTHROPIC_API_KEY`, `MOCK_API_URL`, `AGENT_MODEL`, `LOG_LEVEL` |

Il `mock-api-service` gira su `http://mock-api:8001` e simula microservizi esterni con latenza casuale.
I clienti disponibili nel dataset mock sono: `C001` (Marco Rossi, premium), `C002` (Giulia Bianchi, standard), `C003` (Luca Ferrari, vip).
Qualsiasi altro ID produce un `HTTP 404`.

---

## 2. Tool AI: configurazione e utilizzo

### 2.1 Modello e parametri

Il modello è inizializzato in `CustomerProfileAgent.__init__` con:

```python
self.llm = ChatAnthropic(model=settings.AGENT_MODEL, temperature=0)
```

Il valore di `settings.AGENT_MODEL` definito in `config.py` è `claude-opus-4-6`.
Il parametro `temperature=0` garantisce risposte deterministiche e riproducibili.

I tool vengono associati al modello tramite:

```python
self.llm_with_tools = self.llm.bind_tools(ALL_TOOLS)
```

### 2.2 Tool LangChain registrati

La lista `ALL_TOOLS` esportata da `tools.py` contiene i seguenti sei tool, nell'ordine in cui vengono registrati:

| # | Nome tool | Endpoint HTTP | Scopo |
|---|-----------|---------------|-------|
| 1 | `get_customer_info` | `GET /customers/{customer_id}` | Verifica esistenza cliente e recupera anagrafica |
| 2 | `fetch_customer_data_parallel` | `GET /customers/{id}/orders` + `/loyalty` + `/support` in parallelo | Recupera ordini, loyalty e supporto in una sola invocazione |
| 3 | `get_product_recommendations` | `GET /customers/{customer_id}/recommendations` | Recupera raccomandazioni prodotti per segmento |
| 4 | `get_order_history` | `GET /customers/{customer_id}/orders` | Fallback singolo per storico ordini |
| 5 | `get_loyalty_status` | `GET /customers/{customer_id}/loyalty` | Fallback singolo per stato loyalty |
| 6 | `get_support_history` | `GET /customers/{customer_id}/support` | Fallback singolo per storico supporto |

I tool 4, 5 e 6 sono dichiarati nel commento come "disponibili come fallback", e il system prompt li attiva esplicitamente se `fetch_customer_data_parallel` fallisce per uno o più sotto-servizi.

### 2.3 Pattern di esecuzione

Il sistema prompt in `agent.py` istruisce il modello a seguire un ordine preciso di quattro step:

1. **STEP 1 — Anagrafica**: chiamare `get_customer_info`; se il cliente non esiste, restituire un errore e fermarsi.
2. **STEP 2 — Dati paralleli**: chiamare `fetch_customer_data_parallel` per ottenere ordini, loyalty e supporto in modo efficiente.
3. **STEP 3 — Raccomandazioni**: chiamare `get_product_recommendations`.
4. **STEP 4 — Sintesi**: costruire e restituire il profilo completo in JSON strutturato.

Il doppio livello di parallelismo è il tratto distintivo dell'architettura:
- **Livello 1 (LangChain loop)**: in ogni iterazione, se il modello emette più `tool_calls` simultanee, l'agente le esegue tutte con `asyncio.gather` nei metodi `run` e `run_stream` di `agent.py`.
- **Livello 2 (dentro `fetch_customer_data_parallel`)**: il tool stesso lancia tre chiamate HTTP in parallelo tramite un ulteriore `asyncio.gather(fetch_orders(), fetch_loyalty(), fetch_support(), return_exceptions=True)`.

### 2.4 Retry strategy

Il metodo `_invoke_with_retry` implementa un **exponential backoff** sugli errori `HTTP 529` (API overloaded):

- `max_retries = 5`
- `base_delay = 2.0` secondi
- Il delay per il tentativo `n` è `base_delay * (2 ** attempt)`, quindi: 2s, 4s, 8s, 16s, 32s.
- Se l'errore persiste al quinto tentativo, l'eccezione viene rilanciata.
- Qualsiasi altro `InternalServerError` non 529 viene rilanciato immediatamente.

### 2.5 SSE events emessi

Il metodo `run_stream` è un async generator che emette i seguenti tipi di evento durante l'esecuzione:

| Tipo evento | Quando viene emesso | Campi principali |
|-------------|---------------------|------------------|
| `start` | All'avvio dell'agente | `customer_id` |
| `thinking` | All'inizio di ogni iterazione del loop | `iteration` |
| `tool_start` | Prima dell'esecuzione di ogni tool call | `tool`, `args`, `parallel`, `iteration` |
| `tool_done` | Dopo il completamento di ogni tool call | `tool`, `result` (max 800 caratteri), `iteration` |
| `complete` | Al termine del loop (nessun tool_call o max iterazioni) | `profile`, `elapsed_ms`, `success` |

In caso di errore non gestito, viene emesso un evento di tipo `error`.

---

## 3. Come funziona l'agentic loop

Il core dell'agente è un `while` loop con guardia su `max_iterations = 10`, presente sia in `run` (modalità batch) sia in `run_stream` (modalità SSE):

```python
iteration = 0
max_iterations = 10

while iteration < max_iterations:
    iteration += 1

    # 1. Chiama il modello con i messaggi correnti
    response = await self._invoke_with_retry(messages)
    messages.append(response)

    # 2. Condizione di uscita: nessun tool call → risposta finale
    if not response.tool_calls:
        break

    # 3. Esegue tutti i tool calls dell'iterazione in parallelo
    tool_results = await asyncio.gather(*[
        self._execute_tool(tc) for tc in response.tool_calls
    ])

    # 4. Aggiunge i ToolMessage alla conversazione
    for tc, result in zip(response.tool_calls, tool_results):
        messages.append(ToolMessage(content=result, tool_call_id=tc["id"]))
```

**Condizione di uscita normale**: il modello non emette `tool_calls` nella risposta (ha ricevuto tutti i dati necessari e produce il JSON finale).

**Condizione di uscita anticipata (stop early)**: se `get_customer_info` restituisce `{"error": "Cliente C999 non trovato"}`, il modello interpreta la risposta e, seguendo le istruzioni del system prompt, non emette ulteriori `tool_calls` — il loop termina dopo una sola iterazione.

**Guardia sul massimo di iterazioni**: se dopo 10 iterazioni il modello non ha ancora terminato, il loop si interrompe forzatamente; la risposta finale è quella dell'ultima iterazione disponibile.

Dopo il loop, `run` tenta di estrarre il JSON dalla risposta finale tramite `re.search(r'\{.*\}', final_text, re.DOTALL)` e `json.loads`. Il risultato viene restituito insieme a `execution_meta` (iterazioni, steps, elapsed_ms, model).

---

## 4. Scenari di test

### C001 — Marco Rossi (premium)

| Campo | Dettaglio |
|-------|-----------|
| **Trigger** | `curl -N "http://localhost:8000/profile/stream?customer_id=C001"` |
| **Tool AI coinvolti** | `get_customer_info` → `fetch_customer_data_parallel` → `get_product_recommendations` |
| **Flusso LLM** | Vedi sotto |
| **API endpoint chiamati** | Vedi sotto |
| **SSE events emessi** | Vedi sotto |
| **Risultato atteso** | Profilo JSON completo con segment `premium` |
| **Pattern dimostrato** | Flusso nominale a 3 step con doppio parallelismo |

**Flusso LLM step-by-step:**

1. **Iterazione 1** — Il modello riceve la richiesta per `C001`. Segue il sistema prompt (STEP 1) ed emette una `tool_call` per `get_customer_info(customer_id="C001")`. Non ci sono altre tool call in parallelo a questo step perché il cliente deve essere verificato prima di proseguire.

2. Il tool esegue `GET http://mock-api:8001/customers/C001`. Il mock restituisce `{"id": "C001", "name": "Marco Rossi", "email": "marco.rossi@email.it", "phone": "+39 338 1234567", "segment": "premium", "since": "2019-03-15"}`. Il risultato viene aggiunto come `ToolMessage`.

3. **Iterazione 2** — Il modello ha verificato l'esistenza del cliente. Segue STEP 2 ed emette una `tool_call` per `fetch_customer_data_parallel(customer_id="C001")`. All'interno del tool scattano tre chiamate HTTP in parallelo tramite `asyncio.gather`:
   - `GET http://mock-api:8001/customers/C001/orders` → 3 ordini (totale 747.40€)
   - `GET http://mock-api:8001/customers/C001/loyalty` → tier `Gold`, 1250 punti, next tier `Platinum` a 750 punti
   - `GET http://mock-api:8001/customers/C001/support` → 2 ticket closed, avg_rating 4.5

4. **Iterazione 3** — Il modello ha i dati aggregati. Segue STEP 3 ed emette una `tool_call` per `get_product_recommendations(customer_id="C001")`. Il mock usa il segmento `premium` e restituisce: `Smartwatch Pro X` (€299.00, score 0.92) e `Auricolari Wireless Elite` (€189.00, score 0.88).

5. **Iterazione 4** — Il modello ha tutti i dati. Non emette `tool_calls`. Costruisce il JSON finale (STEP 4) e il loop termina con `break`.

**API endpoint chiamati in sequenza:**

| Step | Metodo | Path | Host |
|------|--------|------|------|
| 1 | GET | `/customers/C001` | `mock-api:8001` |
| 2a | GET | `/customers/C001/orders` | `mock-api:8001` |
| 2b | GET | `/customers/C001/loyalty` | `mock-api:8001` |
| 2c | GET | `/customers/C001/support` | `mock-api:8001` |
| 3 | GET | `/customers/C001/recommendations` | `mock-api:8001` |

Le chiamate 2a, 2b, 2c vengono eseguite concorrentemente all'interno di `fetch_customer_data_parallel`.

**SSE events emessi:**

```
data: {"type": "start", "customer_id": "C001"}
data: {"type": "thinking", "iteration": 1}
data: {"type": "tool_start", "tool": "get_customer_info", "args": {"customer_id": "C001"}, "parallel": false, "iteration": 1}
data: {"type": "tool_done", "tool": "get_customer_info", "result": "...", "iteration": 1}
data: {"type": "thinking", "iteration": 2}
data: {"type": "tool_start", "tool": "fetch_customer_data_parallel", "args": {"customer_id": "C001"}, "parallel": false, "iteration": 2}
data: {"type": "tool_done", "tool": "fetch_customer_data_parallel", "result": "...", "iteration": 2}
data: {"type": "thinking", "iteration": 3}
data: {"type": "tool_start", "tool": "get_product_recommendations", "args": {"customer_id": "C001"}, "parallel": false, "iteration": 3}
data: {"type": "tool_done", "tool": "get_product_recommendations", "result": "...", "iteration": 3}
data: {"type": "thinking", "iteration": 4}
data: {"type": "complete", "profile": {...}, "elapsed_ms": <n>, "success": true}
```

**Risultato atteso (struttura):**

```json
{
  "customer_id": "C001",
  "profile": {
    "personal": { "nome": "Marco Rossi", "segment": "premium", "since": "2019-03-15" },
    "orders": { "total": 3, "total_spent": 747.40 },
    "loyalty": { "tier": "Gold", "points": 1250, "next_tier": "Platinum" },
    "support": { "total_tickets": 2, "open_tickets": 0, "avg_rating": 4.5 },
    "recommendations": [
      { "name": "Smartwatch Pro X", "price": 299.00, "score": 0.92 },
      { "name": "Auricolari Wireless Elite", "price": 189.00, "score": 0.88 }
    ]
  },
  "execution": { "parallel_execution": true }
}
```

**Pattern dimostrato:** flusso nominale a 4 iterazioni con doppio parallelismo. Il flag `parallel_execution: true` viene impostato perché `fetch_customer_data_parallel` lancia tre chiamate HTTP concorrenti.

---

### C002 — Giulia Bianchi (standard)

| Campo | Dettaglio |
|-------|-----------|
| **Trigger** | `curl -N "http://localhost:8000/profile/stream?customer_id=C002"` |
| **Tool AI coinvolti** | `get_customer_info` → `fetch_customer_data_parallel` → `get_product_recommendations` |
| **Flusso LLM** | Identico al pattern C001, dati differenti |
| **API endpoint chiamati** | Stessi path con `C002` |
| **SSE events emessi** | Stessa sequenza di 9 eventi con `customer_id: "C002"` |
| **Risultato atteso** | Profilo JSON con segment `standard`, 0 ticket supporto |
| **Pattern dimostrato** | Robustezza con dataset sparso (nessun ticket, un solo ordine) |

**Flusso LLM step-by-step:**

1. **Iterazione 1** — Il modello emette `get_customer_info(customer_id="C002")`. Il mock restituisce `{"id": "C002", "name": "Giulia Bianchi", "email": "g.bianchi@email.it", "phone": "+39 347 9876543", "segment": "standard", "since": "2021-07-22"}`.

2. **Iterazione 2** — Il modello chiama `fetch_customer_data_parallel(customer_id="C002")`. Le tre chiamate parallele restituiscono:
   - Ordini: 1 ordine (`ORD-2024-101`, €67.00, delivered)
   - Loyalty: tier `Bronze`, 180 punti, next tier `Silver` a 320 punti, 50 punti riscattabili
   - Supporto: lista vuota (`SUPPORT["C002"] = []`), quindi `total_tickets: 0`, `open_tickets: 0`, `avg_rating: 0.0`

3. **Iterazione 3** — Il modello chiama `get_product_recommendations(customer_id="C002")`. Il mock usa segmento `standard` e restituisce: `Cuffie Bluetooth` (€59.99, score 0.85) e `Cover Smartphone` (€15.00, score 0.80).

4. **Iterazione 4** — Nessuna `tool_call`. Il loop termina.

**API endpoint chiamati:**

| Step | Metodo | Path | Host |
|------|--------|------|------|
| 1 | GET | `/customers/C002` | `mock-api:8001` |
| 2a | GET | `/customers/C002/orders` | `mock-api:8001` |
| 2b | GET | `/customers/C002/loyalty` | `mock-api:8001` |
| 2c | GET | `/customers/C002/support` | `mock-api:8001` |
| 3 | GET | `/customers/C002/recommendations` | `mock-api:8001` |

**Risultato atteso (struttura):**

```json
{
  "customer_id": "C002",
  "profile": {
    "personal": { "nome": "Giulia Bianchi", "segment": "standard", "since": "2021-07-22" },
    "orders": { "total": 1, "total_spent": 67.00 },
    "loyalty": { "tier": "Bronze", "points": 180, "next_tier": "Silver", "points_needed": 320 },
    "support": { "total_tickets": 0, "open_tickets": 0 },
    "recommendations": [
      { "name": "Cuffie Bluetooth", "price": 59.99, "score": 0.85 },
      { "name": "Cover Smartphone", "price": 15.00, "score": 0.80 }
    ]
  }
}
```

**Pattern dimostrato:** il sistema gestisce correttamente dataset sparsi — nessun crash quando la lista ticket è vuota e il calcolo `avg_rating` nel mock usa `max(1, ...)` per evitare divisioni per zero. Il modello riceve i dati parziali e costruisce comunque un profilo valido.

---

### C003 — Luca Ferrari (vip)

| Campo | Dettaglio |
|-------|-----------|
| **Trigger** | `curl -N "http://localhost:8000/profile/stream?customer_id=C003"` |
| **Tool AI coinvolti** | `get_customer_info` → `fetch_customer_data_parallel` → `get_product_recommendations` |
| **Flusso LLM** | Identico al pattern nominale, dati ad alto valore |
| **API endpoint chiamati** | Stessi path con `C003` |
| **SSE events emessi** | Stessa sequenza, `customer_id: "C003"` |
| **Risultato atteso** | Profilo con segment `vip`, tier `Platinum`, LTV elevato, ticket aperto |
| **Pattern dimostrato** | Cliente VIP con volume ordini alto e ticket parzialmente aperto |

**Flusso LLM step-by-step:**

1. **Iterazione 1** — `get_customer_info(customer_id="C003")` restituisce `{"id": "C003", "name": "Luca Ferrari", "email": "l.ferrari@email.it", "phone": "+39 329 5554321", "segment": "vip", "since": "2017-11-05"}`.

2. **Iterazione 2** — `fetch_customer_data_parallel(customer_id="C003")` esegue tre chiamate HTTP in parallelo:
   - Ordini: 3 ordini per un totale di €2424.50 (il più recente `ORD-2025-201` è in stato `processing`)
   - Loyalty: tier `Platinum` (tier massimo), 8900 punti totali, 1780 riscattabili, `next_tier: null`, `points_needed: 0`
   - Supporto: 2 ticket — `TKT-201` chiuso con rating 3, `TKT-202` aperto senza rating. Calcolo: `total_tickets: 2`, `open_tickets: 1`, `avg_rating: 3.0` (solo i ticket con rating vengono inclusi nella media)

3. **Iterazione 3** — `get_product_recommendations(customer_id="C003")`. Il mock usa segmento `vip` e restituisce tre prodotti: `Laptop Gaming 4K` (€1899.00, score 0.95), `Monitor UltraWide` (€749.00, score 0.91), `Tastiera Meccanica Pro` (€249.00, score 0.87).

4. **Iterazione 4** — Nessuna `tool_call`. Il modello calcola un LTV stimato elevato e un `churn_risk` verosimilmente `low` data la storicità dal 2017.

**API endpoint chiamati:**

| Step | Metodo | Path | Host |
|------|--------|------|------|
| 1 | GET | `/customers/C003` | `mock-api:8001` |
| 2a | GET | `/customers/C003/orders` | `mock-api:8001` |
| 2b | GET | `/customers/C003/loyalty` | `mock-api:8001` |
| 2c | GET | `/customers/C003/support` | `mock-api:8001` |
| 3 | GET | `/customers/C003/recommendations` | `mock-api:8001` |

**Risultato atteso (struttura):**

```json
{
  "customer_id": "C003",
  "profile": {
    "personal": { "nome": "Luca Ferrari", "segment": "vip", "since": "2017-11-05" },
    "orders": { "total": 3, "total_spent": 2424.50 },
    "loyalty": { "tier": "Platinum", "points": 8900, "redeem_available": 1780, "next_tier": null },
    "support": { "total_tickets": 2, "open_tickets": 1, "avg_rating": 3.0 },
    "recommendations": [
      { "name": "Laptop Gaming 4K", "price": 1899.00, "score": 0.95 },
      { "name": "Monitor UltraWide", "price": 749.00, "score": 0.91 },
      { "name": "Tastiera Meccanica Pro", "price": 249.00, "score": 0.87 }
    ]
  },
  "insights": { "churn_risk": "low" }
}
```

**Pattern dimostrato:** il cliente VIP ha il maggior numero di prodotti raccomandati (3 vs 2 per gli altri segmenti), il tier `Platinum` non ha un `next_tier`, e la presenza di un ticket aperto senza rating viene gestita correttamente sia dal mock (che esclude i `None` dal calcolo della media) che dall'agente.

---

### C999 — Cliente non esistente (test errore)

| Campo | Dettaglio |
|-------|-----------|
| **Trigger** | `curl -N "http://localhost:8000/profile/stream?customer_id=C999"` |
| **Tool AI coinvolti** | Solo `get_customer_info` — stop early |
| **Flusso LLM** | Iterazione 1 → errore → break |
| **API endpoint chiamati** | Solo `GET /customers/C999` |
| **SSE events emessi** | `start` → `thinking` → `tool_start` → `tool_done` → `thinking` → `complete` |
| **Risultato atteso** | `success: false`, messaggio di errore nel profilo |
| **Pattern dimostrato** | Stop early: il modello non chiama altri tool dopo un errore bloccante |

**Flusso LLM step-by-step:**

1. **Iterazione 1** — Il modello emette `get_customer_info(customer_id="C999")`. Il mock-api riceve `GET http://mock-api:8001/customers/C999`, non trova `C999` nel dizionario `CUSTOMERS` e solleva `HTTPException(status_code=404)`. Il tool intercetta `httpx.HTTPStatusError` con `status_code == 404` e restituisce:
   ```python
   {"error": "Cliente C999 non trovato"}
   ```
   Il risultato viene aggiunto come `ToolMessage`.

2. **Iterazione 2** — Il modello riceve il messaggio di errore. Il system prompt istruisce esplicitamente: *"Se il cliente non esiste, restituisci un errore chiaro e FERMATI"*. Il modello non emette `tool_calls`. Il loop valuta `if not response.tool_calls: break` e termina.

3. Il modello costruisce una risposta testuale che segnala il cliente non trovato. Il parser `re.search(r'\{.*\}', final_text, re.DOTALL)` tenta di estrarre JSON ma la risposta è un messaggio di errore: `profile_data` rimane `None`.

**API endpoint chiamati:**

| Step | Metodo | Path | Host | Risposta |
|------|--------|------|------|----------|
| 1 | GET | `/customers/C999` | `mock-api:8001` | `HTTP 404` |

Nessun endpoint di ordini, loyalty, supporto o raccomandazioni viene chiamato.

**SSE events emessi:**

```
data: {"type": "start", "customer_id": "C999"}
data: {"type": "thinking", "iteration": 1}
data: {"type": "tool_start", "tool": "get_customer_info", "args": {"customer_id": "C999"}, "parallel": false, "iteration": 1}
data: {"type": "tool_done", "tool": "get_customer_info", "result": "{\"error\": \"Cliente C999 non trovato\"}", "iteration": 1}
data: {"type": "thinking", "iteration": 2}
data: {"type": "complete", "profile": null, "elapsed_ms": <n>, "success": false}
```

**Risultato atteso:**

```json
{
  "customer_id": "C999",
  "success": false,
  "profile": null,
  "raw_response": "Il cliente C999 non è stato trovato nel sistema. ...",
  "execution_meta": {
    "iterations": 2,
    "steps": [
      { "iteration": 1, "tools_called": ["get_customer_info"], "parallel": false }
    ],
    "elapsed_ms": <n>,
    "model": "claude-opus-4-6"
  }
}
```

**Pattern dimostrato:** lo stop early è il comportamento agentico fondamentale per la gestione degli errori bloccanti. Il modello rispetta il sistema prompt e non esegue chiamate inutili verso i servizi di ordini, loyalty, supporto e raccomandazioni quando la precondizione (esistenza del cliente) non è soddisfatta. Il numero di iterazioni totali è 2 (anziché 4 del flusso nominale) e il campo `success` nel payload `complete` è `false`.
