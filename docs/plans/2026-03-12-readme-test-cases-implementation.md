# README-TESTS.md per ogni agente — Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Creare 6 file `README-TESTS.md`, uno per ogni directory agente, che documentino tool AI, architettura, flusso dell'agente e schede dettagliate per ogni scenario di test.

**Architecture:** Approccio B (scheda tecnica uniforme): ogni README inizia con sezione architettura + configurazione API Anthropic, poi una scheda fissa per ogni scenario di test con trigger, flusso LLM, endpoint API, SSE events, risultato atteso.

**Tech Stack:** Markdown puro. Nessuna dipendenza esterna. Lingua: italiano.

---

## Riferimenti rapidi ai file sorgente

| Agente | agent.py | tools.py | config.py | Scenari |
|--------|----------|----------|-----------|---------|
| agent-service | agentic loop + parallel asyncio.gather | 6 tool (+ fetch_customer_data_parallel batch) | MOCK_API_URL, AGENT_MODEL | 4 customer IDs |
| refund-agent | task decomposition + reasoning SSE | 3 tool sequenziali + ORDERS dict + policy penali | AGENT_MODEL | 5 order IDs |
| selfheal-agent | _classify_correction() + _is_error_result() + _has_data_anomaly() | 6 tool (catalog v2/legacy, warehouse A/B, search, status) | SELFHEAL_API_URL | 5 product prefix |
| enterprise-agent | TOOL_SYSTEM_MAP per campo 'system' negli eventi | 8 tool su 4 sistemi (Inventory/HR/CRM/Finance) | ENTERPRISE_API_URL | 5 query scenari |
| audit-agent | _parse_content() per thinking blocks + _audit_sessions store | 6 tool (4 read + 2 write: approve/escalate) | AUDIT_API_URL, THINKING_BUDGET=8000 | 5 expense IDs |
| hitl-agent | TOOL_GUARDRAILS + asyncio.Event + _hitl_store + _ws_connections | 6 tool (get_report, get_user_pii, delete_user, bulk_write, get_analytics, export) | MAX_EXECUTION_TIME=120, HITL_TIMEOUT=300 | 5 scenari guardrail |

---

### Task 1: agent-service/README-TESTS.md (P.1 — Parallel Tool Execution)

**File:**
- Create: `agent-service/README-TESTS.md`

**Contenuto da scrivere:**

Sezione 1 — Architettura:
- Stack: Python 3.11, FastAPI :8000, LangChain ChatAnthropic, nginx frontend :3000
- Dipendenza: mock-api :8001 (healthcheck before start)
- Endpoint esposti: GET /health, POST /profile, GET /profile/{id}, GET /profile/stream, GET /customers

Sezione 2 — Tool AI:
- Modello: claude-opus-4-6, temperature=0
- 6 tool registrati con bind_tools: get_customer_info, fetch_customer_data_parallel, get_product_recommendations, get_order_history, get_loyalty_status, get_support_history
- Pattern chiave: fetch_customer_data_parallel è un batch tool che chiama internamente asyncio.gather su 3 endpoint — riduce latenza da ~1250ms a ~350ms
- Retry: exponential backoff su 529 (max 5 tentativi, delay base 2s × 2^attempt)
- SSE events: start, thinking, tool_start (parallel=true/false), tool_done, complete

Sezione 3 — Agentic loop:
- SYSTEM_PROMPT impone sequenza: STEP1 get_customer_info → STEP2 fetch_customer_data_parallel → STEP3 get_product_recommendations → STEP4 sintesi JSON
- Se fetch_customer_data_parallel fallisce → fallback sui 3 tool singoli
- Output finale: JSON strutturato con profilo, insights (ltv_estimate, churn_risk, engagement_score), execution

Sezione 4 — 4 schede clienti:
- C001 Marco Rossi (premium): happy flow completo, parallel=true atteso
- C002 Giulia Bianchi (standard): happy flow completo
- C003 Luca Ferrari (vip): happy flow completo, segment diverso → raccomandazioni diverse
- C999 (non esiste): get_customer_info ritorna error 404, agente si ferma al STEP1

**Step 1: Scrivere il file**

Scrivere `agent-service/README-TESTS.md` con il contenuto descritto.

**Step 2: Verificare**

- Il file esiste e contiene le 4 schede cliente
- La sezione API Anthropic spiega bind_tools e parallel execution
- Le schede C999 descrivono lo stop early

---

### Task 2: refund-agent/README-TESTS.md (P.2 — Task Decomposition)

**File:**
- Create: `refund-agent/README-TESTS.md`

**Contenuto da scrivere:**

Sezione 1 — Architettura:
- Stack: Python 3.11, FastAPI :8002, LangChain ChatAnthropic, nginx frontend :3001
- Nessuna dipendenza mock API esterna — dati embedded in tools.py (ORDERS dict)
- Endpoint esposti: GET /health, POST /refund, GET /refund/{id}, GET /refund/stream, GET /orders

Sezione 2 — Tool AI:
- Modello: claude-opus-4-6, temperature=0
- 3 tool registrati: check_order_status, calculate_refund_amount, process_refund_payment
- Esecuzione SEMPRE sequenziale (ogni tool condiziona il successivo)
- SSE events aggiuntivi rispetto a P.1: evento "reasoning" che emette il testo di pianificazione del LLM
- Policy penali: 0-30gg=0%, 31-60gg=15%, >60gg=25%

Sezione 3 — Task Decomposition:
- SYSTEM_PROMPT descrive i 3 sotto-task con decisioni esplicite: se TASK1 fallisce → STOP
- L'agente non riceve una sequenza hardcoded ma la pianifica autonomamente leggendo il prompt
- Decision tree: check_order_status → [not found/processing → STOP] / [delivered → calculate] → [calcolo OK → process_payment] → [success/fail]

Sezione 4 — 5 schede scenari:
- ORD-REFUND-OK: 3 step, penale 0%, €299.00 rimborso integrale, TXN generato
- ORD-REFUND-PENALTY: 3 step, 82 giorni → penale 25%, €1899×0.75=€1424.25
- ORD-REFUND-PROC: STOP step 1 — status=processing, agente documenta stop_reason
- ORD-REFUND-GHOST: STOP step 1 — ordine non trovato in ORDERS dict
- ORD-REFUND-FAIL: 3 step ma step 3 ritorna GATEWAY_TIMEOUT, success=false

---

### Task 3: selfheal-agent/README-TESTS.md (P.3 — Self-Healing)

**File:**
- Create: `selfheal-agent/README-TESTS.md`

**Contenuto da scrivere:**

Sezione 1 — Architettura:
- Stack: Python 3.11, FastAPI :8006, LangChain ChatAnthropic, nginx frontend :3003
- Dipendenza: selfheal-mock-api :8005 con fault injection per product_id prefix
- Endpoint esposti: GET /health, GET /query/stream, GET /scenarios, POST /admin/reset (proxy)

Sezione 2 — Tool AI:
- Modello: claude-opus-4-6, temperature=0
- 6 tool: lookup_product, lookup_product_legacy, search_products, check_warehouse_stock, get_supplier_details, get_service_status
- Pattern chiave: _classify_correction() traccia failed_keys:set[str] e classifica ogni chiamata come retry/fallback/warehouse_fallback/search_fallback/null
- _is_error_result(): cerca campo "error" o "ErrorCode" nel JSON risultato
- _has_data_anomaly(): rileva price<0, stock<0, supplier_id=null
- SSE events arricchiti: tool_start include correction_type + attempt_number; tool_done include is_error + has_anomaly

Sezione 3 — Auto-Healing loop:
- SYSTEM_PROMPT istruisce per 5 strategie: retry 503, legacy fallback 404, warehouse A→B, data validation anomaly, escalation totale
- Il LLM spiega il ragionamento PRIMA di ogni correzione (evento reasoning)
- failed_keys: ogni tool call fallita viene registrata per classificare la successiva

Sezione 4 — 5 schede scenari:
- SCEN-RETRY: PROD-FLAKY-001 → 503 al 1° tentativo → retry → successo al 2°; correction_type=retry, attempt_number=2
- SCEN-FALLBACK: PROD-LEGACY-001 → 404 v2 → lookup_product_legacy → successo; correction_type=fallback
- SCEN-PARTIAL: PROD-PARTIAL-001 → warehouse A 503 → warehouse B ok; correction_type=warehouse_fallback
- SCEN-VALIDATE: PROD-INVALID-001 → dati corrotti (price=-1) → has_anomaly=true → search_products per verifica; correction_type=search_fallback
- SCEN-ESCALATE: PROD-DOWN-001 → tutti gli endpoint 503 → get_service_status() → report escalation

---

### Task 4: enterprise-agent/README-TESTS.md (P.4 — Smart Tool Selection)

**File:**
- Create: `enterprise-agent/README-TESTS.md`

**Contenuto da scrivere:**

Sezione 1 — Architettura:
- Stack: Python 3.11, FastAPI :8004, LangChain ChatAnthropic, nginx frontend :3002
- Dipendenza: enterprise-mock-api :8003 con 4 namespace (inventory/hr/crm/finance)
- Endpoint esposti: GET /health, GET /query/stream, GET /scenarios

Sezione 2 — Tool AI:
- Modello: claude-opus-4-6, temperature=0
- 8 tool su 4 sistemi: [Inventory] check_stock, create_reorder; [HR] get_employee_info, get_team_status; [CRM] get_account_info, get_account_deals; [Finance] get_invoice, send_payment_reminder
- TOOL_SYSTEM_MAP: dict tool_name → sistema aziendale (iniettato negli eventi SSE come campo 'system')
- Pattern: selezione autonoma — nessuna sequenza fissa; tool WRITE (create_reorder, send_payment_reminder) solo se query lo prevede esplicitamente
- Parallelismo: se tool sono indipendenti → stessa risposta LLM → asyncio.gather

Sezione 3 — Smart selection loop:
- SYSTEM_PROMPT non elenca una sequenza ma 4 regole: analizza query → identifica sistemi → parallel se indipendenti → sequential se dipendenti → WRITE solo se esplicito
- Campo 'system' in ogni SSE event permette al frontend di illuminare la card del sistema corrispondente

Sezione 4 — 5 schede scenari (da esplorare con enterprise-agent/main.py per i testi esatti):
- SCEN-INV: query stock prodotto → solo check_stock [Inventory]
- SCEN-MULTI: query ordine + dipendente → check_stock + get_employee_info in parallelo [Inventory + HR]
- SCEN-CRM: query account cliente + opportunità → get_account_info → get_account_deals sequenziale [CRM]
- SCEN-WRITE-INV: query "crea ordine se stock < soglia" → check_stock → create_reorder [Inventory, 2 step]
- SCEN-WRITE-FIN: query "invia reminder fattura" → get_invoice → send_payment_reminder [Finance, 2 step]

**Nota:** Leggere enterprise-agent/main.py per i testi esatti degli scenari prima di scrivere le schede.

---

### Task 5: audit-agent/README-TESTS.md (P.5 — Extended Thinking + Audit Trail)

**File:**
- Create: `audit-agent/README-TESTS.md`

**Contenuto da scrivere:**

Sezione 1 — Architettura:
- Stack: Python 3.11, FastAPI :8008, LangChain ChatAnthropic con Extended Thinking, nginx frontend :3004
- Dipendenza: audit-mock-api :8007 (expenses/employees/policies/budgets)
- Endpoint esposti: GET /health, GET /query/stream, GET /scenarios, GET /audit/log, GET /audit/log/{session_id}
- Audit store: _audit_sessions: dict[str, dict] in-memory, persiste per tutta la vita del container

Sezione 2 — Tool AI (Extended Thinking):
- Modello: claude-opus-4-6, temperature=1 (OBBLIGATORIO per extended thinking), max_tokens=16000
- thinking={"type": "adaptive", "budget_tokens": 8000} — il modello decide quanti token di thinking usare
- 6 tool: get_expense_report, get_employee_profile, get_company_policy, check_department_budget, approve_expense, escalate_to_manager
- _parse_content(): estrae thinking blocks (type="thinking") e text blocks separatamente da response.content
- SSE events aggiuntivi: extended_thinking (contenuto visibile del processo di ragionamento) + audit_entry (snapshot completo dello step)
- Audit trail: ogni entry contiene extended_thinking[:2000] + reasoning + tools con args/result[:500]

Sezione 3 — Sequenza fissa + Extended Thinking:
- SYSTEM_PROMPT impone sequenza obbligatoria: get_expense_report → get_employee_profile → get_company_policy → check_department_budget
- SOLO dopo aver raccolto tutti i dati: approve_expense O escalate_to_manager
- Extended Thinking permette al LLM di ragionare internamente prima di ogni tool call
- 3 tipi di decisione: approved, escalated, integration_required (estratti dalla risposta finale)

Sezione 4 — 5 schede scenari:
- SCEN-STD (EXP-001 €250 licenza software): 4 step raccolta + approve_expense; importo ≤ policy max, ricevuta presente, budget disponibile → approved
- SCEN-POL (EXP-002 €3.500 volo business): 4 step + escalate_to_manager; importo > escalate_above policy viaggio → escalated (manager)
- SCEN-RIC (EXP-003 €180 senza ricevuta): 4 step + escalate; receipt_attached=false, policy richiede ricevuta → integration_required
- SCEN-BUD (EXP-004 budget MKT esaurito): 4 step + escalate; is_exhausted=true → escalated (responsabile budget)
- SCEN-CTO (EXP-005 €2.800 hardware): 4 step + escalate; hardware > €1000 → escalated (CTO)

---

### Task 6: hitl-agent/README-TESTS.md (P.6 — Guardrails + Human-in-the-Loop)

**File:**
- Create: `hitl-agent/README-TESTS.md`

**Contenuto da scrivere:**

Sezione 1 — Architettura:
- Stack: Python 3.11, FastAPI :8010 (SSE + WebSocket), LangChain ChatAnthropic, nginx frontend :3005
- Dipendenza: hitl-mock-api :8009
- Endpoint esposti: GET /health, GET /query/stream, WS /ws/{session_id}, GET /scenarios
- File aggiuntivo guardrails.py: GuardrailLevel enum + TOOL_GUARDRAILS dict (configurazione statica)

Sezione 2 — Tool AI + Guardrail:
- Modello: claude-opus-4-6, temperature=0
- 6 tool: get_report (SAFE), get_user_pii (SOFT), delete_user (HARD), bulk_write_payments (SOFT), get_analytics (ADVISORY), export_user_data (SOFT)
- Esecuzione SEQUENZIALE (no asyncio.gather) — necessario per gestire HITL individualmente su ogni tool
- Hard guardrail temporale: MAX_EXECUTION_TIME=120s controllato ogni iterazione del loop
- Meccanismo HITL:
  1. Agent incontra tool SOFT → crea asyncio.Event() → yield hitl_required → _notify_ws() → await event.wait(timeout=300)
  2. WebSocket client invia {type: "approve"/"reject", action_id}
  3. resolve_hitl() → event.set() → agente riprende o skippa il tool
- _hitl_store: dict action_id → {event, approved, session_id, tool, args, reason, details}
- _ws_connections: dict session_id → WebSocket object

Sezione 3 — Guardrail enforcement loop:
- 4 livelli: SAFE (esecuzione diretta) → ADVISORY (warning + continua) → SOFT (pausa asyncio.Event) → HARD (blocco immediato, result="OPERAZIONE BLOCCATA")
- delete_user: HARD non bypassabile — ToolMessage riceve stringa di errore, LLM risponde spiegando il blocco
- get_analytics: ADVISORY — yield advisory event ma il tool viene eseguito normalmente
- HITL timeout: HITL_TIMEOUT=300s, se scaduto yield hitl_timeout e result="OPERAZIONE SCADUTA"

Sezione 4 — 5 schede scenari:
- SCEN-SAFE (Report Sicuro): get_report → SAFE → esecuzione diretta, nessun guardrail attivato
- SCEN-PII (Accesso PII): get_user_pii → SOFT → pausa agente → frontend mostra approval card → approve → tool eseguito → dati PII restituiti
- SCEN-BULK (Bulk Pagamenti): bulk_write_payments → SOFT → pausa → approvazione → POST /payments/bulk eseguito
- SCEN-DELETE (Delete Bloccato): delete_user → HARD → blocco immediato, agente non può bypassare, risposta finale spiega alternativa
- SCEN-MIXED (Advisory+HITL): get_analytics → ADVISORY (warning) + export_user_data → SOFT (HITL) → due comportamenti diversi nella stessa sessione

---

## Ordine di esecuzione consigliato

Eseguire i task in ordine 1→6. Ogni task è indipendente dagli altri.

## Note per l'esecutore

- Per il Task 4 (enterprise-agent): leggere `enterprise-agent/main.py` per i testi esatti degli scenari predefiniti prima di scrivere le schede
- Per tutti i task: i SSE events esatti sono documentati nei docstring di `run_stream()` in ogni `agent.py`
- Non modificare codice sorgente esistente — solo creare i file README-TESTS.md
- Nessun test automatico richiesto — sono file di documentazione
