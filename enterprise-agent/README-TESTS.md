# Enterprise Integration Agent — Scenari di Test

## 1. Architettura del servizio

L'`enterprise-agent` è il **P.4 — Smart Tool Selection**: un agente AI che riceve una query in linguaggio naturale e seleziona autonomamente quali dei 4 sistemi aziendali interrogare, usando parallelismo quando i tool sono indipendenti e sequenzialità quando ogni step dipende dal risultato del precedente.

| Componente | Dettaglio |
|---|---|
| Servizio agente | `enterprise-agent` — porta 8004 |
| Mock API aziendale | `enterprise-mock-api` — porta 8003 (hostname: `enterprise-mock-api`) |
| Modello LLM | `claude-opus-4-6` (da `config.py`) |
| Temperatura | `0` (deterministico) |
| Streaming | SSE (`text/event-stream`) via `/query/stream?q=...` |
| Retry su overload | Exponential backoff, max 5 tentativi, delay base 2s |

Il flusso di una richiesta:

```
Client → GET /query/stream?q=...
          ↓
    EnterpriseAgent.run_stream()
          ↓
    LLM (claude-opus-4-6) con tool binding
          ↓
    Tool execution → enterprise-mock-api:8003
          ↓
    SSE events: start → thinking → reasoning → tool_start → tool_done → complete
```

---

## 2. Tool AI: configurazione e utilizzo

### 2.1 Modello e parametri

Il modello è configurato in `config.py` e istanziato in `agent.py`:

```python
self.llm = ChatAnthropic(
    model=settings.AGENT_MODEL,   # "claude-opus-4-6"
    anthropic_api_key=settings.ANTHROPIC_API_KEY,
    temperature=0,
)
self.llm_with_tools = self.llm.bind_tools(ALL_TOOLS)
```

`temperature=0` garantisce selezione dei tool deterministica e riproducibile nei test.

### 2.2 I 4 sistemi aziendali e i loro tool

| Sistema | Tool | Tipo | Endpoint |
|---|---|---|---|
| **Inventory** | `check_stock(product_id)` | READ | `GET /inventory/products/{product_id}` |
| **Inventory** | `create_reorder(product_id, quantity)` | **WRITE** | `POST /inventory/purchase-orders` |
| **HR** | `get_employee_info(employee_id)` | READ | `GET /hr/employees/{employee_id}` |
| **HR** | `get_team_status(team_id)` | READ | `GET /hr/teams/{team_id}` |
| **CRM** | `get_account_info(account_id)` | READ | `GET /crm/accounts/{account_id}` |
| **CRM** | `get_account_deals(account_id)` | READ | `GET /crm/accounts/{account_id}/deals` |
| **Finance** | `get_invoice(invoice_id)` | READ | `GET /finance/invoices/{invoice_id}` |
| **Finance** | `send_payment_reminder(account_id, invoice_id)` | **WRITE** | `POST /finance/payment-reminders` |

I tool WRITE (`create_reorder` e `send_payment_reminder`) sono eseguiti dall'agente solo se la query lo prevede esplicitamente, come indicato nel system prompt e nelle docstring dei tool stessi.

### 2.3 TOOL_SYSTEM_MAP — campo `system` negli eventi SSE

`TOOL_SYSTEM_MAP` è un dizionario Python definito in `tools.py`:

```python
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
```

**Questa mappa è logica Python pura, non nota al LLM.** Il modello non la vede e non la usa per selezionare i tool: sceglie autonomamente in base alle docstring dei tool stessi (es. `"[Sistema: Inventory Management]"`, `"[Sistema: CRM — Vendite]"`).

`TOOL_SYSTEM_MAP` viene usata esclusivamente dall'agentic loop in `agent.py` per iniettare il campo `system` negli eventi SSE `tool_start` e `tool_done`:

```python
system = TOOL_SYSTEM_MAP.get(tc["name"], "unknown")
yield {"type": "tool_start", "tool": tc["name"], "system": system, ...}
```

Questo permette al frontend/consumer SSE di sapere quale sistema aziendale è stato interrogato, senza che il LLM ne sia a conoscenza esplicita.

### 2.4 Pattern di selezione autonoma

Il LLM riceve il system prompt con la lista dei sistemi e le regole di selezione, e decide autonomamente:

- **Quali tool chiamare**: in base alla semantica della query e alle docstring
- **Quanti tool per step**: se indipendenti → stessa risposta (parallelo); se dipendenti → step separati (sequenziale)
- **Se eseguire azioni WRITE**: solo se la query lo richiede esplicitamente

Regola chiave dal system prompt:
> "Se più tool sono indipendenti tra loro, richiedili nella stessa risposta (esecuzione parallela). Se hai bisogno di un dato da un tool per decidere quale altro tool chiamare, usa step sequenziali."

### 2.5 Retry strategy

L'invocazione LLM è protetta da `_invoke_with_retry()`:

- Max 5 tentativi
- Gestisce solo `anthropic.InternalServerError` con status code `529` (API overloaded)
- Exponential backoff: delay = `2.0 * (2 ^ attempt)` → 2s, 4s, 8s, 16s
- Tutti gli altri errori vengono rilanciati immediatamente

### 2.6 SSE events emessi

| Tipo evento | Quando | Campi rilevanti |
|---|---|---|
| `start` | Inizio elaborazione | `query` |
| `thinking` | Ogni invocazione LLM | `iteration` |
| `reasoning` | Se il LLM emette testo prima/dopo tool calls | `text`, `iteration` |
| `tool_start` | Prima dell'esecuzione di ogni tool | `tool`, `system`, `args`, `parallel`, `iteration` |
| `tool_done` | Dopo l'esecuzione di ogni tool | `tool`, `system`, `result` (max 800 char), `iteration` |
| `complete` | Fine elaborazione | `answer`, `elapsed_ms`, `success` |
| `error` | Errore non recuperabile | `error` |

Il campo `parallel: true` in `tool_start` indica che in questo step il LLM ha richiesto più tool contemporaneamente (eseguiti con `asyncio.gather`).

---

## 3. Come funziona l'agentic loop (Smart Tool Selection)

```
┌─────────────────────────────────────────────────────────────┐
│  run_stream(query)                                          │
│                                                             │
│  messages = [SystemMessage, HumanMessage(query)]            │
│                                                             │
│  LOOP (max 10 iterazioni):                                  │
│    1. yield "thinking"                                      │
│    2. response = await LLM.ainvoke(messages)  ← con retry  │
│    3. Se testo di ragionamento → yield "reasoning"          │
│    4. Se NO tool_calls → yield "reasoning" + break          │
│    5. Per ogni tool call → yield "tool_start" (con system)  │
│    6. asyncio.gather(*[execute(tc) for tc in tool_calls])   │
│       → esecuzione parallela di tutti i tool nello step     │
│    7. Per ogni risultato → yield "tool_done" (con system)   │
│    8. Append ToolMessage in messages                        │
│    9. Torna al loop (il LLM vede i risultati e decide)      │
│                                                             │
│  yield "complete"                                           │
└─────────────────────────────────────────────────────────────┘
```

Il parallelismo è implicito nel comportamento del LLM: quando restituisce più `tool_calls` in una singola risposta, tutti vengono eseguiti in parallelo con `asyncio.gather`. Il numero di step del loop corrisponde al numero di "round" di tool calls che il modello decide di fare.

---

## 4. Scenari di test

---

### SCEN-A — Verifica Stock Ordine Cliente

**Query**: `Acme Corporation ha un ordine pending per 15 unità di PROD-001 (Laptop Pro X1). Verifica se abbiamo stock sufficiente nel magazzino per evadere l'ordine.`

| Campo | Dettaglio |
|---|---|
| **Trigger** | `curl -N "http://localhost:8004/query/stream?q=Acme%20Corporation%20ha%20un%20ordine%20pending%20per%2015%20unit%C3%A0%20di%20PROD-001%20(Laptop%20Pro%20X1).%20Verifica%20se%20abbiamo%20stock%20sufficiente%20nel%20magazzino%20per%20evadere%20l'ordine."` |
| **Sistemi coinvolti** | `[Inventory]` `[CRM]` |
| **Tipo operazione** | READ (entrambi i tool sono READ) |

**Tool AI selezionati** (ordine di selezione):

| # | Tool | Sistema | Note |
|---|---|---|---|
| 1 | `check_stock("PROD-001")` | `inventory` | Verifica disponibilità Laptop Pro X1 |
| 2 | `get_account_info("ACC-ACME")` | `crm` | Recupera dettagli ordine pending Acme |

**Parallelismo**: i due tool vengono richiesti nello **stesso step LLM** (`parallel: true`) perché sono entrambi READ e indipendenti — la risposta dell'uno non influenza la chiamata dell'altro. `asyncio.gather` li esegue concorrentemente.

**Flusso LLM**:

- Step 1 (iteration=1): il LLM analizza la query, identifica che servono dati dal magazzino e dal CRM, richiede entrambi i tool in parallelo
- Step 2 (iteration=2): ricevuti i risultati, il LLM elabora: stock=12 vs richiesti=15 → insufficiente; produce il report finale senza ulteriori tool call

**API endpoint chiamati**:

| Metodo | Path | Host |
|---|---|---|
| GET | `/inventory/products/PROD-001` | `enterprise-mock-api:8003` |
| GET | `/crm/accounts/ACC-ACME` | `enterprise-mock-api:8003` |

**SSE events chiave**:

```
{"type": "start", "query": "..."}
{"type": "thinking", "iteration": 1}
{"type": "tool_start", "tool": "check_stock",    "system": "inventory", "args": {"product_id": "PROD-001"}, "parallel": true,  "iteration": 1}
{"type": "tool_start", "tool": "get_account_info","system": "crm",       "args": {"account_id": "ACC-ACME"}, "parallel": true,  "iteration": 1}
{"type": "tool_done",  "tool": "check_stock",    "system": "inventory", "result": "...", "iteration": 1}
{"type": "tool_done",  "tool": "get_account_info","system": "crm",       "result": "...", "iteration": 1}
{"type": "thinking", "iteration": 2}
{"type": "complete", "answer": "...", "elapsed_ms": ..., "success": true}
```

**Risultato atteso**:

> **[Magazzino]** PROD-001 Laptop Pro X1: stock attuale = 12 unità, stock minimo = 20 unità. Livello: low. Riordino suggerito: sì.
> **[CRM]** Acme Corporation (ACC-ACME, tier enterprise): ordine pending di 15 unità PROD-001 con data richiesta 2025-03-15.
> **Analisi**: stock disponibile (12) insufficiente per evadere l'ordine (15 richieste). Deficit: 3 unità. Raccomandazione: avviare riassortimento urgente prima di confermare l'ordine al cliente.

**Pattern dimostrato**: selezione di tool da 2 sistemi distinti in un unico step parallelo quando le query sono indipendenti — ottimizzazione della latenza.

---

### SCEN-B — Responsabile Deal e Disponibilità Team

**Query**: `Chi gestisce il deal con TechStart SRL nel CRM? Il suo team ha disponibilità per supportare un'implementazione urgente questa settimana?`

| Campo | Dettaglio |
|---|---|
| **Trigger** | `curl -N "http://localhost:8004/query/stream?q=Chi%20gestisce%20il%20deal%20con%20TechStart%20SRL%20nel%20CRM%3F%20Il%20suo%20team%20ha%20disponibilit%C3%A0%20per%20supportare%20un'implementazione%20urgente%20questa%20settimana%3F"` |
| **Sistemi coinvolti** | `[CRM]` `[HR]` |
| **Tipo operazione** | READ (tutti i tool sono READ) |

**Tool AI selezionati** (ordine di selezione):

| # | Tool | Sistema | Note |
|---|---|---|---|
| 1 | `get_account_deals("ACC-TECH")` | `crm` | Trova i deal e il deal owner |
| 2 | `get_employee_info("EMP-004")` | `hr` | Recupera dettagli del responsabile (Andrea Greco) |
| 3 | `get_team_status("TEAM-SALES")` | `hr` | Verifica disponibilità del team di appartenenza |

**Parallelismo**: esecuzione **sequenziale forzata** in 3 step separati, perché ogni passo dipende dal risultato del precedente:
- Step 1: serve chiamare `get_account_deals` per sapere chi è il deal owner (EMP-004) — l'ID non è noto a priori
- Step 2: serve `get_employee_info("EMP-004")` per ricavare `team_id = "TEAM-SALES"` — non si può chiamare `get_team_status` senza questo dato
- Step 3: solo ora si può chiamare `get_team_status("TEAM-SALES")`

**Flusso LLM**:

- Step 1 (iteration=1): il LLM decide di partire dal CRM per trovare i deal di TechStart → `get_account_deals("ACC-TECH")` (`parallel: false`)
- Step 2 (iteration=2): dalla risposta estrae `owner_id = "EMP-004"` → `get_employee_info("EMP-004")` (`parallel: false`)
- Step 3 (iteration=3): dalla risposta estrae `team_id = "TEAM-SALES"` → `get_team_status("TEAM-SALES")` (`parallel: false`)
- Step 4 (iteration=4): tutti i dati raccolti → produce il report finale

**API endpoint chiamati**:

| Metodo | Path | Host |
|---|---|---|
| GET | `/crm/accounts/ACC-TECH/deals` | `enterprise-mock-api:8003` |
| GET | `/hr/employees/EMP-004` | `enterprise-mock-api:8003` |
| GET | `/hr/teams/TEAM-SALES` | `enterprise-mock-api:8003` |

**SSE events chiave**:

```
{"type": "start", "query": "..."}
{"type": "thinking", "iteration": 1}
{"type": "tool_start", "tool": "get_account_deals", "system": "crm", "args": {"account_id": "ACC-TECH"}, "parallel": false, "iteration": 1}
{"type": "tool_done",  "tool": "get_account_deals", "system": "crm", "result": "...", "iteration": 1}
{"type": "thinking", "iteration": 2}
{"type": "tool_start", "tool": "get_employee_info", "system": "hr",  "args": {"employee_id": "EMP-004"}, "parallel": false, "iteration": 2}
{"type": "tool_done",  "tool": "get_employee_info", "system": "hr",  "result": "...", "iteration": 2}
{"type": "thinking", "iteration": 3}
{"type": "tool_start", "tool": "get_team_status",   "system": "hr",  "args": {"team_id": "TEAM-SALES"},  "parallel": false, "iteration": 3}
{"type": "tool_done",  "tool": "get_team_status",   "system": "hr",  "result": "...", "iteration": 3}
{"type": "thinking", "iteration": 4}
{"type": "complete", "answer": "...", "elapsed_ms": ..., "success": true}
```

**Risultato atteso**:

> **[CRM]** TechStart SRL (ACC-TECH): deal attivi — "Startup Pack Q1" (€48.000, stage: proposal, prob. 65%) e "Supporto Premium 12m" (€12.000, won). Deal owner: EMP-004.
> **[HR]** Responsabile: Andrea Greco, ruolo Account Manager, team TEAM-SALES.
> **[HR]** TEAM-SALES: capacità utilizzata 85%, disponibilità: limited, 8 task aperti. Progetti in corso: Acme Corp renewal Q1, TechStart onboarding, Target Q1 €450k.
> **Analisi**: il team è operativo ma a capacità limitata. Supportare un'implementazione urgente questa settimana è possibile ma richiede una prioritizzazione esplicita dei carichi.

**Pattern dimostrato**: sequenzialità forzata a 3 step — il LLM sa che non può conoscere `team_id` senza prima interrogare HR su `employee_id`, che a sua volta richiede il `deal owner` dal CRM.

---

### SCEN-C — Fattura Scaduta → Sollecito Automatico

**Query**: `Controlla lo stato della fattura FAT-2025-001. Se risulta scaduta, invia immediatamente un sollecito di pagamento al cliente.`

| Campo | Dettaglio |
|---|---|
| **Trigger** | `curl -N "http://localhost:8004/query/stream?q=Controlla%20lo%20stato%20della%20fattura%20FAT-2025-001.%20Se%20risulta%20scaduta%2C%20invia%20immediatamente%20un%20sollecito%20di%20pagamento%20al%20cliente."` |
| **Sistemi coinvolti** | `[Finance]` |
| **Tipo operazione** | READ + **WRITE** (`send_payment_reminder` è WRITE) |

**Tool AI selezionati** (ordine di selezione):

| # | Tool | Sistema | Tipo | Note |
|---|---|---|---|---|
| 1 | `get_invoice("FAT-2025-001")` | `finance` | READ | Verifica status fattura |
| 2 | `send_payment_reminder("ACC-ACME", "FAT-2025-001")` | `finance` | **WRITE** | Solo se status=overdue |

**Parallelismo**: esecuzione **sequenziale forzata** in 2 step — il WRITE può avvenire solo dopo aver verificato che la fattura sia effettivamente in stato `overdue`. Il LLM non può anticipare l'azione senza prima leggere lo stato.

**Flusso LLM**:

- Step 1 (iteration=1): il LLM chiama `get_invoice("FAT-2025-001")` per leggere lo stato (`parallel: false`)
- Step 2 (iteration=2): riceve `status: "overdue"`, `days_overdue: 18` → la condizione è soddisfatta → chiama `send_payment_reminder("ACC-ACME", "FAT-2025-001")` (`parallel: false`)
- Step 3 (iteration=3): riceve conferma invio → produce il report finale

**API endpoint chiamati**:

| Metodo | Path | Host |
|---|---|---|
| GET | `/finance/invoices/FAT-2025-001` | `enterprise-mock-api:8003` |
| POST | `/finance/payment-reminders` | `enterprise-mock-api:8003` |

**SSE events chiave**:

```
{"type": "start", "query": "..."}
{"type": "thinking", "iteration": 1}
{"type": "tool_start", "tool": "get_invoice",           "system": "finance", "args": {"invoice_id": "FAT-2025-001"}, "parallel": false, "iteration": 1}
{"type": "tool_done",  "tool": "get_invoice",           "system": "finance", "result": "...", "iteration": 1}
{"type": "thinking", "iteration": 2}
{"type": "tool_start", "tool": "send_payment_reminder", "system": "finance", "args": {"account_id": "ACC-ACME", "invoice_id": "FAT-2025-001"}, "parallel": false, "iteration": 2}
{"type": "tool_done",  "tool": "send_payment_reminder", "system": "finance", "result": "...", "iteration": 2}
{"type": "thinking", "iteration": 3}
{"type": "complete", "answer": "...", "elapsed_ms": ..., "success": true}
```

**Risultato atteso**:

> **[Finance]** Fattura FAT-2025-001 — Acme Corporation (ACC-ACME): importo €45.000, scadenza 2025-02-14, stato: overdue, ritardo: 18 giorni. Descrizione: Fornitura hardware Q4 2024 — Lotto 3.
> **[Finance — WRITE]** Condizione soddisfatta (overdue). Sollecito REM-0001 inviato via email a j.smith@acme.com. Importo sollecitato: €45.000, giorni di ritardo: 18.
> **Azione eseguita**: sollecito di pagamento inviato automaticamente come richiesto.

**Pattern dimostrato**: azione WRITE condizionale — il LLM esegue il write solo dopo aver verificato la precondizione (status=overdue) tramite il READ precedente, rispettando la regola del system prompt.

---

### SCEN-D — Riassortimento Magazzino Critico

**Query**: `Il magazzino segnala scorte critiche su PROD-002 (Monitor UltraWide 34"). Verifica lo stock e crea un ordine di riassortimento da 50 pezzi se necessario.`

| Campo | Dettaglio |
|---|---|
| **Trigger** | `curl -N "http://localhost:8004/query/stream?q=Il%20magazzino%20segnala%20scorte%20critiche%20su%20PROD-002%20(Monitor%20UltraWide%2034%22).%20Verifica%20lo%20stock%20e%20crea%20un%20ordine%20di%20riassortimento%20da%2050%20pezzi%20se%20necessario."` |
| **Sistemi coinvolti** | `[Inventory]` |
| **Tipo operazione** | READ + **WRITE** (`create_reorder` è WRITE) |

**Tool AI selezionati** (ordine di selezione):

| # | Tool | Sistema | Tipo | Note |
|---|---|---|---|---|
| 1 | `check_stock("PROD-002")` | `inventory` | READ | Verifica livello stock Monitor UltraWide |
| 2 | `create_reorder("PROD-002", 50)` | `inventory` | **WRITE** | Solo se stock < min_stock |

**Parallelismo**: esecuzione **sequenziale** in 2 step — il WRITE viene eseguito solo dopo aver confermato che lo stock è effettivamente sotto soglia. La condizione `stock < min_stock` deve essere verificata prima di creare l'ordine.

**Flusso LLM**:

- Step 1 (iteration=1): il LLM chiama `check_stock("PROD-002")` per verificare il livello attuale (`parallel: false`)
- Step 2 (iteration=2): riceve `stock: 3`, `min_stock: 15`, `stock_level: "critical"`, `reorder_suggested: true` → condizione confermata → chiama `create_reorder("PROD-002", 50)` (`parallel: false`)
- Step 3 (iteration=3): riceve conferma ordine PO creato → produce il report finale

**API endpoint chiamati**:

| Metodo | Path | Host |
|---|---|---|
| GET | `/inventory/products/PROD-002` | `enterprise-mock-api:8003` |
| POST | `/inventory/purchase-orders` | `enterprise-mock-api:8003` |

**SSE events chiave**:

```
{"type": "start", "query": "..."}
{"type": "thinking", "iteration": 1}
{"type": "tool_start", "tool": "check_stock",    "system": "inventory", "args": {"product_id": "PROD-002"}, "parallel": false, "iteration": 1}
{"type": "tool_done",  "tool": "check_stock",    "system": "inventory", "result": "...", "iteration": 1}
{"type": "thinking", "iteration": 2}
{"type": "tool_start", "tool": "create_reorder", "system": "inventory", "args": {"product_id": "PROD-002", "quantity": 50}, "parallel": false, "iteration": 2}
{"type": "tool_done",  "tool": "create_reorder", "system": "inventory", "result": "...", "iteration": 2}
{"type": "thinking", "iteration": 3}
{"type": "complete", "answer": "...", "elapsed_ms": ..., "success": true}
```

**Risultato atteso**:

> **[Magazzino]** PROD-002 Monitor UltraWide 34": stock attuale = 3 unità, stock minimo = 15 unità. Livello: critical (sotto il 30% della soglia minima). Prezzo unitario: €749,00. Fornitore: DisplayCo Italia. Magazzino: Milano B1.
> **[Magazzino — WRITE]** Scorte critiche confermate (3 < 15). Ordine di riassortimento creato: PO-0001 — 50 unità Monitor UltraWide 34", valore totale €37.450,00. Fornitore: DisplayCo Italia. Consegna stimata: 2025-03-25.
> **Azione eseguita**: purchase order PO-0001 emesso come richiesto.

**Pattern dimostrato**: WRITE condizionale su un singolo sistema — il LLM verifica prima lo stato (READ), poi decide se procedere con il write in base ai dati ricevuti (stock_level=critical, reorder_suggested=true).

---

### SCEN-E — Overview Multi-Sistema: Acme Corp

**Query**: `Dammi una panoramica completa su Acme Corporation: deal attivi nel CRM, chi è il responsabile account, e lo stato della fattura FAT-2025-001.`

| Campo | Dettaglio |
|---|---|
| **Trigger** | `curl -N "http://localhost:8004/query/stream?q=Dammi%20una%20panoramica%20completa%20su%20Acme%20Corporation%3A%20deal%20attivi%20nel%20CRM%2C%20chi%20%C3%A8%20il%20responsabile%20account%2C%20e%20lo%20stato%20della%20fattura%20FAT-2025-001."` |
| **Sistemi coinvolti** | `[CRM]` `[HR]` `[Finance]` |
| **Tipo operazione** | READ (tutti i tool sono READ) |

**Tool AI selezionati** (ordine di selezione):

| # | Tool | Sistema | Step | Note |
|---|---|---|---|---|
| 1 | `get_account_info("ACC-ACME")` | `crm` | Step 1 (parallelo) | Dati account e owner_id |
| 2 | `get_account_deals("ACC-ACME")` | `crm` | Step 1 (parallelo) | Deal attivi |
| 3 | `get_invoice("FAT-2025-001")` | `finance` | Step 1 (parallelo) | Stato fattura |
| 4 | `get_employee_info("EMP-001")` | `hr` | Step 2 (sequenziale) | Dettagli responsabile (Sofia Conti) |

**Parallelismo**:
- **Step 1 (massimo parallelismo)**: `get_account_info`, `get_account_deals` e `get_invoice` vengono richiesti contemporaneamente (`parallel: true`) perché sono tutti READ indipendenti — nessuno dipende dal risultato dell'altro
- **Step 2 (sequenziale)**: solo dopo lo step 1 il LLM conosce `owner_id = "EMP-001"` (da `get_account_info`) e può chiamare `get_employee_info("EMP-001")`

**Flusso LLM**:

- Step 1 (iteration=1): il LLM identifica 3 query indipendenti (account, deals, fattura) e le richiede in parallelo
- Step 2 (iteration=2): dai risultati estrae `owner_id = "EMP-001"` → chiama `get_employee_info("EMP-001")` per completare la panoramica
- Step 3 (iteration=3): tutti i dati raccolti → produce il report finale

**API endpoint chiamati**:

| Metodo | Path | Host |
|---|---|---|
| GET | `/crm/accounts/ACC-ACME` | `enterprise-mock-api:8003` |
| GET | `/crm/accounts/ACC-ACME/deals` | `enterprise-mock-api:8003` |
| GET | `/finance/invoices/FAT-2025-001` | `enterprise-mock-api:8003` |
| GET | `/hr/employees/EMP-001` | `enterprise-mock-api:8003` |

**SSE events chiave**:

```
{"type": "start", "query": "..."}
{"type": "thinking", "iteration": 1}
{"type": "tool_start", "tool": "get_account_info",  "system": "crm",     "args": {"account_id": "ACC-ACME"},        "parallel": true,  "iteration": 1}
{"type": "tool_start", "tool": "get_account_deals", "system": "crm",     "args": {"account_id": "ACC-ACME"},        "parallel": true,  "iteration": 1}
{"type": "tool_start", "tool": "get_invoice",       "system": "finance", "args": {"invoice_id": "FAT-2025-001"},    "parallel": true,  "iteration": 1}
{"type": "tool_done",  "tool": "get_account_info",  "system": "crm",     "result": "...", "iteration": 1}
{"type": "tool_done",  "tool": "get_account_deals", "system": "crm",     "result": "...", "iteration": 1}
{"type": "tool_done",  "tool": "get_invoice",       "system": "finance", "result": "...", "iteration": 1}
{"type": "thinking", "iteration": 2}
{"type": "tool_start", "tool": "get_employee_info", "system": "hr",      "args": {"employee_id": "EMP-001"},        "parallel": false, "iteration": 2}
{"type": "tool_done",  "tool": "get_employee_info", "system": "hr",      "result": "...", "iteration": 2}
{"type": "thinking", "iteration": 3}
{"type": "complete", "answer": "...", "elapsed_ms": ..., "success": true}
```

**Risultato atteso**:

> **[CRM]** Acme Corporation (ACC-ACME, tier enterprise): valore annuale €280.000, cliente dal 2021-03-10. Contatto: John Smith (j.smith@acme.com). Ordine pending: 15 unità PROD-001.
> **[CRM]** Deal attivi: "Rinnovo Enterprise 2025" (DEAL-001) — €280.000, stage: negotiation, probabilità 80%, chiusura prevista 2025-03-31. Nota: "In attesa conferma disponibilità PROD-001 per chiudere."
> **[HR]** Responsabile account: Sofia Conti (EMP-001), ruolo Account Executive, team TEAM-SALES (s.conti@company.it).
> **[Finance]** Fattura FAT-2025-001: €45.000, stato: overdue, ritardo 18 giorni (scaduta il 2025-02-14). Descrizione: Fornitura hardware Q4 2024 — Lotto 3.
> **Sintesi**: account strategico con deal da €280k in fase di negoziazione avanzata, ma situazione finanziaria critica (fattura scaduta di €45k). Si raccomanda di sbloccare urgentemente la fattura e verificare la disponibilità di PROD-001 per non perdere il deal.

**Pattern dimostrato**: massimo parallelismo (3 sistemi in un singolo step) seguito da un secondo step sequenziale necessario per recuperare i dati del responsabile il cui ID era noto solo dopo il primo step — bilanciamento ottimale tra parallelismo e dipendenze.
