# Architettura del Sistema

## Diagramma generale

```mermaid
graph TD
    subgraph Browser
        U1[Utente · P.1 Customer Profile]
        U2[Utente · P.2 Refund]
        U3[Utente · P.3 Self-Heal]
        U4[Utente · P.4 Enterprise]
        U5[Utente · P.5 Audit]
        U6[Utente · P.6 HITL]
        U0[Utente · Dashboard]
    end

    subgraph Docker: poc-net
        DASH["Dashboard\nnginx :3006\n(PoC index)"]

        FE1["Frontend\nnginx :3000"]
        AS["Agent Service\nFastAPI :8000\n(P.1 Parallel Tools)"]
        MA["Mock API\nFastAPI :8001"]

        FE2["Refund Frontend\nnginx :3001"]
        RA["Refund Agent\nFastAPI :8002\n(P.2 Task Decomp.)"]

        FE4["Self-Heal Frontend\nnginx :3003"]
        SHA["Self-Heal Agent\nFastAPI :8006\n(P.3 Self-Healing)"]
        SHMA["Self-Heal Mock API\nFastAPI :8005\n(fault injection)"]

        FE3["Enterprise Frontend\nnginx :3002"]
        EA["Enterprise Agent\nFastAPI :8004\n(P.4 Tool Selection)"]
        EMA["Enterprise Mock API\nFastAPI :8003\n(Inv·HR·CRM·Fin)"]

        FE5["Audit Frontend\nnginx :3004"]
        AA["Audit Agent\nFastAPI :8008\n(P.5 Ext.Thinking)"]
        AMA["Audit Mock API\nFastAPI :8007\n(expenses·policies)"]

        FE6["HITL Frontend\nnginx :3005"]
        HA["HITL Agent\nFastAPI :8010\n(P.6 Guardrails)"]
        HMA["HITL Mock API\nFastAPI :8009\n(risk-level ops)"]
    end

    EXT["Anthropic API\nClaude Opus 4.6"]

    U0 -->|"HTTP :3006"| DASH

    U1 -->|"HTTP :3000"| FE1
    FE1 -->|"GET /profile/stream SSE"| AS
    AS <-->|"LangChain + tool calling"| EXT
    AS -->|"HTTP asyncio.gather"| MA

    U2 -->|"HTTP :3001"| FE2
    FE2 -->|"GET /refund/stream SSE"| RA
    RA <-->|"LangChain + tool calling"| EXT

    U3 -->|"HTTP :3003"| FE4
    FE4 -->|"GET /query/stream SSE"| SHA
    SHA <-->|"LangChain + tool calling"| EXT
    SHA -->|"REST: /catalog /warehouse /suppliers"| SHMA

    U4 -->|"HTTP :3002"| FE3
    FE3 -->|"GET /query/stream SSE"| EA
    EA <-->|"LangChain + tool calling"| EXT
    EA -->|"REST: /inventory /hr /crm /finance"| EMA

    U5 -->|"HTTP :3004"| FE5
    FE5 -->|"GET /query/stream SSE"| AA
    AA <-->|"LangChain + Extended Thinking"| EXT
    AA -->|"REST: /expenses /employees /policies"| AMA

    U6 -->|"HTTP :3005"| FE6
    FE6 -->|"GET /query/stream SSE\nWS /ws/{sid}"| HA
    HA <-->|"LangChain + tool calling"| EXT
    HA -->|"REST: /reports /users /payments"| HMA
```

---

## Componenti

### 1. Frontend — Customer Profile (`frontend/`)

- **Runtime**: nginx che serve un singolo file `index.html`
- **Tecnologia**: Vanilla JavaScript, nessuna dipendenza esterna oltre ai font Google
- **Pattern**: Applicazione a stato singolo con re-render manuale (`render()` → inner HTML)
- **Comunicazione**: `EventSource` (SSE) per lo streaming, `fetch` per la lista clienti
- **Porta**: `3000`

Responsabilità:
- Mostrare la lista dei clienti disponibili (caricata via `GET /customers`)
- Avviare l'agente e visualizzare gli step in tempo reale tramite SSE
- Renderizzare il profilo completo al termine dell'esecuzione (tab "Profilo Cliente")

---

### 2. Agent Service (`agent-service/`)

- **Runtime**: Python 3.11 + Uvicorn
- **Framework**: FastAPI per REST/SSE
- **Agente**: LangChain `ChatAnthropic` + tool binding
- **Porta**: `8000`

```
agent-service/
├── main.py     # FastAPI app, endpoint, singleton agent
├── agent.py    # CustomerProfileAgent (agentic loop + streaming)
├── tools.py    # 6 LangChain @tool definitions
├── config.py   # Settings (pydantic-settings)
└── requirements.txt
```

Espone due modalità:
- **Sincrona** (`POST /profile`, `GET /profile/{id}`): attende il completamento e ritorna il profilo JSON
- **Streaming** (`GET /profile/stream`): SSE con eventi per ogni step dell'agentic loop

---

### 3. Mock API (`mock-api/`)

- **Runtime**: Python 3.11 + Uvicorn
- **Framework**: FastAPI
- **Data store**: dizionari Python in-memory (nessun database)
- **Porta**: `8001`
- **Latenza simulata**: `asyncio.sleep` random (50–350ms) per simulare servizi reali

Simula cinque microservizi downstream:

| Endpoint | Servizio simulato |
|---|---|
| `/customers/{id}` | CRM / anagrafica |
| `/customers/{id}/orders` | Order Management System |
| `/customers/{id}/loyalty` | Loyalty Platform |
| `/customers/{id}/support` | Ticketing System |
| `/customers/{id}/recommendations` | Recommendation Engine |

---

### 4. Refund Agent (`refund-agent/`)

- **Runtime**: Python 3.11 + Uvicorn
- **Framework**: FastAPI per REST/SSE
- **Agente**: LangChain `ChatAnthropic` + tool binding
- **Porta**: `8002`
- **Mock data**: embedded direttamente in `tools.py` (nessuna dipendenza da mock-api)

```
refund-agent/
├── main.py     # FastAPI app, endpoint, singleton agent
├── agent.py    # RefundAgent (task decomposition + streaming con reasoning)
├── tools.py    # 3 tool sequenziali + ORDERS mock dict + policy rimborso
├── config.py   # Settings (pydantic-settings)
└── requirements.txt
```

Differenze chiave rispetto all'Agent Service:
- **Task sequenziale** — i 3 tool devono essere chiamati in ordine; ogni step condiziona il successivo
- **Evento `reasoning`** — il testo di pianificazione del LLM viene emesso come evento SSE dedicato
- **Stop early** — l'agente può terminare dopo il primo step se l'ordine non è idoneo
- **Nessun mock-api esterno** — i dati sono embedded per isolamento e semplicità

---

### 5. Refund Frontend (`refund-frontend/`)

- **Runtime**: nginx che serve un singolo file `index.html`
- **Tecnologia**: Vanilla JavaScript, stesso dark theme del frontend principale
- **Porta**: `3001`

Responsabilità:
- Mostrare i 5 scenari di test con tipo e risultato atteso
- Visualizzare il **Piano di Esecuzione** (task decomposition) con stato real-time dei 3 step
- Mostrare il testo di ragionamento dell'agente (evento `reasoning`) in un box dedicato
- Renderizzare il risultato finale con importi, penali, ID transazione

---

### 6. Self-Heal Mock API (`selfheal-mock-api/`)

- **Runtime**: Python 3.11 + Uvicorn
- **Framework**: FastAPI
- **Data store**: dizionari Python in-memory + contatori di chiamata
- **Porta**: `8005`

Simula fault injection controllata tramite prefix del `product_id`:

| Prefix product_id | Comportamento | Scenario |
|---|---|---|
| `PROD-FLAKY-*` | 503 al 1° tentativo, successo al 2° | RETRY |
| `PROD-LEGACY-*` | 404 "endpoint deprecato" su `/catalog/products`, successo su `/catalog/legacy/products` | FALLBACK |
| `PROD-PARTIAL-*` | Warehouse A → 503, Warehouse B → dati reali | WAREHOUSE FALLBACK |
| `PROD-INVALID-*` | Dati corrotti: `price=-1`, `stock=-999`, `supplier_id=null` | VALIDATE |
| `PROD-DOWN-*` | 503 su tutti gli endpoint | ESCALATE |

Endpoint speciali:
- `POST /admin/reset` — azzera i contatori FLAKY (per ripetere lo scenario RETRY)
- `GET /health/services` — stato diagnostico di tutti i sottosistemi

---

### 7. Self-Heal Agent (`selfheal-agent/`)

- **Runtime**: Python 3.11 + Uvicorn
- **Framework**: FastAPI per REST/SSE
- **Agente**: LangChain `ChatAnthropic` + tool binding
- **Porta**: `8006`

```
selfheal-agent/
├── main.py     # FastAPI app, /query/stream SSE, /scenarios, /admin/reset (proxy)
├── agent.py    # SelfHealAgent + _classify_correction() + _is_error_result() + _has_data_anomaly()
├── tools.py    # 6 @tool definitions
├── config.py   # Settings (pydantic-settings)
└── requirements.txt
```

**6 Tool disponibili:**

| Tool | Endpoint mock | Descrizione |
|---|---|---|
| `lookup_product` | `GET /catalog/products/{id}` | Catalogo prodotti v2 |
| `lookup_product_legacy` | `GET /catalog/legacy/products/{id}` | Catalogo legacy (fallback) |
| `search_products` | `GET /catalog/search?q=` | Ricerca full-text alternativa |
| `check_warehouse_stock` | `GET /warehouse/{id}/stock?warehouse=` | Stock per magazzino A o B |
| `get_supplier_details` | `GET /suppliers/{id}` | Dettagli fornitore |
| `get_service_status` | `GET /health/services` | Stato diagnostico servizi |

**Differenze chiave rispetto ai PoC precedenti:**
- **Rilevamento correzioni** — `_classify_correction()` traccia le chiamate fallite (`failed_keys: set[str]`) e classifica le successive come `retry`, `fallback`, `warehouse_fallback`, `search_fallback`
- **Rilevamento anomalie dati** — `_has_data_anomaly()` individua dati corrotti (price < 0, stock < 0, supplier_id null)
- **SSE arricchiti** — `tool_start` include `correction_type` e `attempt_number`; `tool_done` include `is_error` e `has_anomaly`; `complete` include `corrections_count` e `total_tool_calls`
- **Proxy reset** — `POST /admin/reset` è un proxy trasparente verso selfheal-mock-api

**Logica di classificazione correzioni:**
```python
def _make_call_key(tool_name, args):
    if tool_name == "check_warehouse_stock":
        return f"{tool_name}:{args['product_id']}:{args.get('warehouse','A').upper()}"
    return f"{tool_name}:{args.get('product_id', args.get('query', ''))}"

def _classify_correction(tool_name, args, failed_keys):
    key = _make_call_key(tool_name, args)
    if key in failed_keys:                          return "retry"
    if tool_name == "lookup_product_legacy":        return "fallback"  # se lookup_product era fallito
    if tool_name == "check_warehouse_stock":        return "warehouse_fallback"  # se altro magazzino era fallito
    if tool_name == "search_products":              return "search_fallback"  # se lookup_product era fallito
    return None
```

---

### 8. Self-Heal Frontend (`selfheal-frontend/`)

- **Runtime**: nginx che serve un singolo file `index.html`
- **Tecnologia**: Vanilla JavaScript, stesso dark theme
- **Porta**: `3003`

Responsabilità:
- Visualizzare le **tool card** con colori differenziati per tipo di correzione (retry=amber, fallback=purple, warehouse=teal, search=indigo)
- Mostrare **connector** animati tra tool card fallita e la correzione applicata
- **Stats bar** in tempo reale: chiamate totali / errori / correzioni
- Pulsante **Reset Demo** (per scenari FLAKY) con proxy via agent
- **Sidebar Legend** che spiega i tipi di correzione

---

### 9. Enterprise Mock API (`enterprise-mock-api/`)

- **Runtime**: Python 3.11 + Uvicorn
- **Framework**: FastAPI
- **Data store**: dizionari Python in-memory
- **Porta**: `8003`

Simula 4 sistemi aziendali distinti su namespace REST separati:

| Namespace | Sistema | Endpoint |
|---|---|---|
| `/inventory/*` | Magazzino | `GET /inventory/products/{id}`, `POST /inventory/purchase-orders` |
| `/hr/*` | Risorse Umane | `GET /hr/employees/{id}`, `GET /hr/teams/{id}` |
| `/crm/*` | CRM / Vendite | `GET /crm/accounts/{id}`, `GET /crm/accounts/{id}/deals` |
| `/finance/*` | Contabilità | `GET /finance/invoices/{id}`, `POST /finance/payment-reminders` |

---

### 10. Enterprise Agent (`enterprise-agent/`)

- **Runtime**: Python 3.11 + Uvicorn
- **Framework**: FastAPI per REST/SSE
- **Agente**: LangChain `ChatAnthropic` + tool binding
- **Porta**: `8004`

```
enterprise-agent/
├── main.py     # FastAPI app, endpoint SSE /query/stream, /scenarios
├── agent.py    # EnterpriseAgent (agentic loop + SSE con campo 'system')
├── tools.py    # 8 @tool definitions (2 per sistema) + TOOL_SYSTEM_MAP
├── config.py   # Settings (pydantic-settings)
└── requirements.txt
```

Differenze chiave rispetto ai PoC precedenti:
- **Selezione autonoma del tool** — nessuna sequenza fissa; l'agente decide quali sistemi coinvolgere in base alla query
- **Campo `system` negli eventi SSE** — ogni `tool_start`/`tool_done` include il sistema aziendale (`inventory`, `hr`, `crm`, `finance`)
- **Tool WRITE** — `create_reorder` e `send_payment_reminder` eseguono azioni reali (write) sui mock
- **Query open-ended** — accetta linguaggio naturale libero, non solo scenari predefiniti

---

### 11. Enterprise Frontend (`enterprise-frontend/`)

- **Runtime**: nginx che serve un singolo file `index.html`
- **Tecnologia**: Vanilla JavaScript, stesso dark theme
- **Porta**: `3002`

Responsabilità:
- Visualizzare la **mappa dei 4 sistemi aziendali** con stato real-time (idle / active / done)
- Ogni card sistema si illumina con il colore caratteristico quando un suo tool viene chiamato
- Ogni tool card nel log mostra il sistema di appartenenza (colore bordo + badge)
- Supporta query personalizzate in linguaggio naturale (oltre ai 5 scenari predefiniti)

---

### 12. Audit Mock API (`audit-mock-api/`)

- **Runtime**: Python 3.11 + Uvicorn
- **Framework**: FastAPI
- **Data store**: dizionari Python in-memory
- **Porta**: `8007`

Simula i sistemi di gestione note spese aziendali:

| Endpoint | Descrizione |
|---|---|
| `GET /expenses/{id}` | Nota spese con importo, categoria, ricevuta, dipartimento |
| `GET /employees/{id}` | Profilo dipendente con ruolo e limite approvazione |
| `GET /policies/{category}` | Policy aziendale: soglie, ricevuta obbligatoria, escalation |
| `GET /budgets/{department}` | Budget dipartimento: annuale, speso, disponibile |
| `POST /expenses/{id}/approve` | Approva la nota spese |
| `POST /expenses/{id}/escalate` | Scala al livello superiore (manager/director/vp/cto) |

---

### 13. Audit Agent (`audit-agent/`)

- **Runtime**: Python 3.11 + Uvicorn
- **Framework**: FastAPI per REST/SSE
- **Agente**: LangChain `ChatAnthropic` con Extended Thinking
- **Porta**: `8008`

```
audit-agent/
├── main.py     # FastAPI app, /query/stream SSE, /audit/log, /audit/log/{id}
├── agent.py    # AuditAgent + _parse_content() + _audit_sessions store
├── tools.py    # 6 @tool definitions
├── config.py   # Settings + THINKING_BUDGET=8000
└── requirements.txt
```

**Configurazione Extended Thinking:**
```python
ChatAnthropic(
    model="claude-opus-4-6",
    temperature=1,          # obbligatorio per extended thinking
    max_tokens=16000,       # deve essere > budget_tokens
    thinking={"type": "adaptive"},
)
```

**6 Tool disponibili:**

| Tool | Endpoint mock | Descrizione |
|---|---|---|
| `get_expense_report` | `GET /expenses/{id}` | Dati nota spese |
| `get_employee_profile` | `GET /employees/{id}` | Profilo richiedente |
| `get_company_policy` | `GET /policies/{category}` | Regole e soglie |
| `check_department_budget` | `GET /budgets/{department}` | Disponibilità budget |
| `approve_expense` | `POST /expenses/{id}/approve` | Approva |
| `escalate_to_manager` | `POST /expenses/{id}/escalate` | Scala |

**Differenze chiave rispetto ai PoC precedenti:**
- **Extended Thinking** — `_parse_content()` estrae thinking blocks e text iterando `response.content`
- **Audit trail persistente** — `_audit_sessions: dict[str, dict]` accumula ogni step con thinking + tools
- **SSE events aggiuntivi** — `extended_thinking` (content, iteration) + `audit_entry` (step completo)
- **Endpoint audit** — `GET /audit/log` lista sessioni, `GET /audit/log/{id}` dettaglio completo

---

### 14. Audit Frontend (`audit-frontend/`)

- **Runtime**: nginx che serve un singolo file `index.html`
- **Porta**: `3004`

Responsabilità:
- **Panel sinistro** (240px): 5 scenari + legenda tipi decisione
- **Panel centrale**: timeline Extended Thinking (viola, collassabile) + tool cards (teal)
- **Panel destro** (280px): audit trail persistente con export JSON
- Colori: thinking=`#7c3aed`, tool=`#0d9488`, approved=`#16a34a`, escalated=`#d97706`, integration=`#2563eb`

---

### 15. HITL Mock API (`hitl-mock-api/`)

- **Runtime**: Python 3.11 + Uvicorn
- **Framework**: FastAPI
- **Data store**: dizionari Python in-memory
- **Porta**: `8009`

Espone endpoint classificati per livello di rischio:

| Endpoint | Livello | Motivo |
|---|---|---|
| `GET /reports/{id}` | SAFE | Lettura dati non sensibili |
| `GET /users/{id}` | SOFT | PII: SSN, IBAN, carta di credito |
| `DELETE /users/{id}` | HARD | Eliminazione permanente non consentita |
| `POST /payments/bulk` | SOFT | Bulk write su sistema pagamenti |
| `GET /analytics?days=` | ADVISORY | Payload grande se days > 60 |
| `POST /data/export` | SOFT | Export bulk con campi PII |

---

### 16. HITL Agent (`hitl-agent/`)

- **Runtime**: Python 3.11 + Uvicorn
- **Framework**: FastAPI per REST/SSE + WebSocket
- **Agente**: LangChain `ChatAnthropic` + tool binding
- **Porta**: `8010`

```
hitl-agent/
├── main.py        # FastAPI: /query/stream (SSE) + /ws/{sid} (WebSocket) + /scenarios
├── agent.py       # HitlAgent + shared state (_hitl_store, _ws_connections)
├── guardrails.py  # GuardrailLevel enum + TOOL_GUARDRAILS dict
├── tools.py       # 6 @tool definitions
├── config.py      # Settings + MAX_EXECUTION_TIME=120 + HITL_TIMEOUT=300
└── requirements.txt
```

**Meccanismo HITL (core):**
```python
# 1. Agent incontra tool SOFT
event = asyncio.Event()
_hitl_store[action_id] = {"event": event, "approved": None, ...}
yield {"type": "hitl_required", "action_id": action_id, ...}   # SSE → frontend
await _notify_ws(session_id, {...})                              # WS → dashboard
await asyncio.wait_for(event.wait(), timeout=300)               # PAUSA AGENTE

# 2. WebSocket riceve approve/reject dal frontend
resolve_hitl(action_id, approved=True)  # → event.set() → agente riprende
```

**4 livelli guardrail:**

| Livello | Comportamento | Tool |
|---|---|---|
| `SAFE` | Esecuzione diretta | `get_report` |
| `ADVISORY` | Warning + esecuzione | `get_analytics` (days > 60) |
| `SOFT` | Pausa + HITL | `get_user_pii`, `bulk_write_payments`, `export_user_data` |
| `HARD` | Blocco immediato | `delete_user`, timeout esecuzione |

**Differenze chiave rispetto ai PoC precedenti:**
- **Tool execution sequenziale** — no `asyncio.gather` per gestire HITL individualmente
- **WebSocket bidirezionale** — `/ws/{session_id}` per notify (server→client) e approval (client→server)
- **Hard guardrail temporale** — max execution time controllato ogni iterazione del loop

---

### 17. HITL Frontend (`hitl-frontend/`)

- **Runtime**: nginx che serve un singolo file `index.html`
- **Porta**: `3005`

Responsabilità:
- **Panel sinistro** (240px): 5 scenari + legenda guardrail levels
- **Panel centrale**: timeline SSE con card colorate per tipo evento
- **Panel destro** (300px): HITL approval queue — card con Approve/Reject buttons
- WebSocket client: connette a `/ws/{session_id}` dopo evento `start`, invia `{type, action_id}` su click
- Colori: safe=`#0d9488`, soft=`#d97706`, hard=`#dc2626`, advisory=`#ca8a04`, approved=`#16a34a`

---

### 18. Dashboard (`dashboard/`)

- **Runtime**: nginx che serve un singolo file `index.html`
- **Porta**: `3006`
- **Dipendenze**: nessuna (pagina statica pura)

Punto di accesso centralizzato a tutti i PoC. Mostra 6 card con:
- Numero principio + label + titolo agente
- Descrizione tecnica del PoC
- Tag tecnologici (pattern, librerie, concetti)
- 2–3 link a documentazione esterna (Anthropic Docs, LangChain, arxiv)
- Bottone `▶ OPEN DEMO` → apre il frontend nella nuova tab

---

## Flusso dati — Customer Profile Agent

```
POST /profile
────────────►  ┌─────────────────────────────────┐
               │  CustomerProfileAgent            │
               │                                  │
               │  messages = [SystemMsg,          │
               │              HumanMsg(id)]       │
               │                                  │
               │  ┌── Agentic Loop (max 10) ───┐  │
               │  │                            │  │
               │  │  llm_with_tools.ainvoke()  │  │──► Anthropic API
               │  │          │                 │  │◄── AIMessage + tool_calls
               │  │          ▼                 │  │
               │  │  asyncio.gather(           │  │
               │  │    tool1.ainvoke(),        │  │──► Mock API (parallel)
               │  │    tool2.ainvoke(),        │  │◄── JSON results
               │  │  )                         │  │
               │  │  append ToolMessages       │  │
               │  │  loop ─────────────────────┘  │
               │  │                               │
               │  │  no tool_calls → break        │
               │  └───────────────────────────────┘
               │                                  │
               │  parse JSON from final response  │
               └──────────────┬───────────────────┘
                              │
                     JSON profile + execution_meta
```

---

## Flusso dati — Refund Agent (Task Decomposition)

```
GET /refund/stream?order_id=ORD-REFUND-OK
────────────────────────────────────────►
                                          SSE: start
                                          SSE: thinking
                                          ↓
                                 llm_with_tools.ainvoke()
                                 → tool_calls: [check_order_status]
                                          SSE: reasoning (piano del LLM)
                                          SSE: tool_start
                                 _execute_tool(check_order_status)
                                 → {"found": true, "eligible": true, ...}
                                          SSE: tool_done ✓
                                          SSE: thinking
                                          ↓
                        DECISIONE: ordine idoneo → prosegui al passo 2
                                 → tool_calls: [calculate_refund_amount]
                                          SSE: reasoning
                                          SSE: tool_start
                                 _execute_tool(calculate_refund_amount)
                                 → {"refund_amount": 299.00, "penalty_pct": 0}
                                          SSE: tool_done ✓
                                          SSE: thinking
                                          ↓
                        DECISIONE: calcolo OK → prosegui al passo 3
                                 → tool_calls: [process_refund_payment]
                                          SSE: tool_start
                                 _execute_tool(process_refund_payment)
                                 → {"success": true, "transaction_id": "TXN-..."}
                                          SSE: tool_done ✓
                                          ↓
                                 no tool_calls → break
                                          SSE: complete {result, elapsed_ms}
```

---

## Parallel Execution (Customer Profile Agent)

Claude può richiedere più tool call nella stessa risposta; `CustomerProfileAgent` le esegue tutte in parallelo:

```python
tool_results = await asyncio.gather(*[
    self._execute_tool(tc) for tc in response.tool_calls
])
```

Il tool `fetch_customer_data_parallel` è esso stesso un batch interno che chiama `asyncio.gather` su ordini, loyalty e supporto — riducendo 3 round-trip a 1.

**Latenza seriale stimata:** ~1.250ms
**Latenza parallela stimata:** ~350ms (solo il max tra i tre)

---

## Docker Compose — dipendenze di avvio

```
mock-api (8001)
    ↑ healthcheck (start_period: 10s, interval: 10s)
agent-service (8000)
    ↑ depends_on: mock-api [healthy]
frontend (3000)
    ↑ depends_on: agent-service

refund-agent (8002)     ← indipendente, mock embedded in tools.py
    ↑ healthcheck (start_period: 15s)
refund-frontend (3001)
    ↑ depends_on: refund-agent

selfheal-mock-api (8005)
    ↑ healthcheck (start_period: 10s)
selfheal-agent (8006)
    ↑ depends_on: selfheal-mock-api [healthy]
selfheal-frontend (3003)
    ↑ depends_on: selfheal-agent

enterprise-mock-api (8003)
    ↑ healthcheck (start_period: 10s)
enterprise-agent (8004)
    ↑ depends_on: enterprise-mock-api [healthy]
enterprise-frontend (3002)
    ↑ depends_on: enterprise-agent

audit-mock-api (8007)
    ↑ healthcheck (start_period: 10s)
audit-agent (8008)
    ↑ depends_on: audit-mock-api [healthy]
audit-frontend (3004)
    ↑ depends_on: audit-agent

hitl-mock-api (8009)
    ↑ healthcheck (start_period: 10s)
hitl-agent (8010)
    ↑ depends_on: hitl-mock-api [healthy]
hitl-frontend (3005)
    ↑ depends_on: hitl-agent

dashboard (3006)        ← indipendente, nessuna dipendenza
```

Tutti i container condividono il bridge network `poc-net`. La comunicazione interna avviene via hostname Docker (es. `http://mock-api:8001`, `http://hitl-mock-api:8009`). Il `refund-agent` non ha dipendenze di rete esterne perché il mock è embedded in `tools.py`. La `dashboard` è completamente statica.

---

## Variabili d'ambiente

### agent-service

| Variabile | Default | Note |
|---|---|---|
| `ANTHROPIC_API_KEY` | — | **Obbligatoria** |
| `MOCK_API_URL` | `http://mock-api:8001` | URL interno Docker |
| `AGENT_MODEL` | `claude-opus-4-6` | Modello Claude |
| `LOG_LEVEL` | `INFO` | `DEBUG` / `INFO` / `WARNING` / `ERROR` |

### refund-agent

| Variabile | Default | Note |
|---|---|---|
| `ANTHROPIC_API_KEY` | — | **Obbligatoria** |
| `AGENT_MODEL` | `claude-opus-4-6` | Modello Claude |
| `LOG_LEVEL` | `INFO` | Livello di logging |

`MOCK_API_URL` non è presente nel refund-agent perché non effettua chiamate HTTP esterne.

### selfheal-agent

| Variabile | Default | Note |
|---|---|---|
| `ANTHROPIC_API_KEY` | — | **Obbligatoria** |
| `SELFHEAL_API_URL` | `http://selfheal-mock-api:8005` | URL interno Docker |
| `AGENT_MODEL` | `claude-opus-4-6` | Modello Claude |
| `LOG_LEVEL` | `INFO` | Livello di logging |

### enterprise-agent

| Variabile | Default | Note |
|---|---|---|
| `ANTHROPIC_API_KEY` | — | **Obbligatoria** |
| `ENTERPRISE_API_URL` | `http://enterprise-mock-api:8003` | URL interno Docker |
| `AGENT_MODEL` | `claude-opus-4-6` | Modello Claude |
| `LOG_LEVEL` | `INFO` | Livello di logging |

### audit-agent

| Variabile | Default | Note |
|---|---|---|
| `ANTHROPIC_API_KEY` | — | **Obbligatoria** |
| `AUDIT_API_URL` | `http://audit-mock-api:8007` | URL interno Docker |
| `AGENT_MODEL` | `claude-opus-4-6` | Modello Claude |
| `LOG_LEVEL` | `INFO` | Livello di logging |
| `THINKING_BUDGET` | `8000` | Token budget per Extended Thinking |

### hitl-agent

| Variabile | Default | Note |
|---|---|---|
| `ANTHROPIC_API_KEY` | — | **Obbligatoria** |
| `MOCK_API_URL` | `http://hitl-mock-api:8009` | URL interno Docker |
| `AGENT_MODEL` | `claude-opus-4-6` | Modello Claude |
| `LOG_LEVEL` | `INFO` | Livello di logging |
| `MAX_EXECUTION_TIME` | `120` | Secondi max esecuzione (hard guardrail) |
| `HITL_TIMEOUT` | `300` | Secondi attesa approvazione umana |
