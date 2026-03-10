# AI Microservices — Agentic POC

Proof-of-concept di **sistemi agentici** basati su LangChain + Claude che dimostrano sei principi fondamentali degli agenti AI: dal tool use parallelo ai guardrail con approvazione umana in tempo reale.

> Documentazione estesa: [`docs/`](./docs/)

---

## Indice

- [Panoramica](#panoramica)
- [Architettura](#architettura)
- [Servizi](#servizi)
- [Quickstart](#quickstart)
- [API Reference](#api-reference)
- [Documentazione moduli](#documentazione-moduli)
- [Stack tecnologico](#stack-tecnologico)

---

## Panoramica

Il progetto contiene **sei PoC distinti**, uno per principio, ciascuno su un gruppo di container indipendenti (mock-api + agent + frontend):

### P.1 — Parallel Tool Execution (`agent-service`, porta 8000)

Costruisce un profilo cliente completo interrogando in parallelo fino a 5 microservizi tramite `asyncio.gather`. Riduce la latenza da O(n) a O(1) rispetto all'esecuzione sequenziale.

- **Parallel tool execution** — più tool eseguiti nello stesso step via `asyncio.gather`
- **Fallback automatico** — se il batch parallelo fallisce, scende ai tool singoli
- **SSE streaming** — eventi in tempo reale durante l'esecuzione

### P.2 — Task Decomposition (`refund-agent`, porta 8002)

Dato l'obiettivo "Rimborsa ordine X", l'agente scompone autonomamente il compito in sotto-task sequenziali e decide se proseguire o fermarsi in base all'esito di ogni step.

- **Task Decomposition** — pianifica autonomamente 3 sotto-task sequenziali
- **Decision making** — interrompe il piano se un prerequisito non è soddisfatto
- **5 scenari di test** — happy flow, penale 25%, ordine in lavorazione, non trovato, gateway failure
- **Reasoning visibile** — testo di pianificazione del LLM come evento SSE separato

### P.3 — Self-Healing & Resilience (`selfheal-agent`, porta 8006)

Fault injection controllata su 5 modalità di errore. L'agente rileva automaticamente il tipo di anomalia (retry 503, legacy fallback, warehouse parziale, dati corrotti, sistema down) e applica la strategia corretta.

- **Rilevamento correzioni** — classifica ogni tool call come retry / fallback / warehouse_fallback / search_fallback
- **Anomaly detection** — individua dati corrotti (price < 0, stock < 0, supplier_id null)
- **SSE arricchiti** — `correction_type` e `attempt_number` su ogni tool event

### P.4 — Smart Tool Selection (`enterprise-agent`, porta 8004)

L'agente seleziona autonomamente tra 8 tool su 4 sistemi aziendali (Inventory, HR, CRM, Finance), usando parallelismo quando i tool sono indipendenti e sequenzialità quando necessario. Include operazioni di scrittura.

- **Selezione autonoma** — nessuna sequenza fissa, scelta basata sulla query
- **Campo `system`** — ogni evento SSE include il sistema aziendale coinvolto
- **Tool WRITE** — `create_reorder` e `send_payment_reminder` eseguono azioni reali

### P.5 — Extended Thinking & Audit Trail (`audit-agent`, porta 8008)

Approvazione note spese con Extended Thinking di Claude: il processo di ragionamento interno è reso visibile e persistito in un audit trail consultabile. Ogni decisione è tracciabile con thinking blocks completi.

- **Extended Thinking** — `thinking.type=adaptive`, `max_tokens=16000`
- **Audit trail persistente** — sessioni in-memory con endpoint `GET /audit/log/{session_id}`
- **3 tipi di decisione** — approved / escalated / integration_required

### P.6 — Guardrails & Human-in-the-Loop (`hitl-agent`, porta 8010)

Hard guardrail (DELETE bloccato, max exec time), soft guardrail con pausa HITL (PII, bulk write, export) e advisory (payload grande). L'approvazione avviene in tempo reale tramite WebSocket: l'agente si mette in pausa con `asyncio.Event` e attende la decisione umana.

- **4 livelli guardrail** — SAFE / ADVISORY / SOFT (HITL) / HARD (non bypassabile)
- **WebSocket bidirezionale** — agente pausa → notifica dashboard → utente approva/rifiuta → agente riprende
- **Tool execution sequenziale** — per gestire HITL individualmente su ogni tool

---

## Architettura

```
┌───────────────────────────────────────────────────────────────────────┐
│                         Docker Network: poc-net                        │
│                                                                        │
│  ┌─────────────┐  SSE/REST  ┌──────────────────┐                      │
│  │  Frontend   │ ─────────► │  Agent Service   │ ──► Anthropic API    │
│  │  nginx:3000 │ ◄───────── │  FastAPI:8000    │                      │
│  └─────────────┘            │  CustomerProfile  │                      │
│                             │  Agent (LC)       │                      │
│                             └────────┬──────────┘                      │
│                                      │ HTTP asyncio.gather             │
│                             ┌────────▼──────────┐                      │
│                             │  Mock API         │                      │
│                             │  FastAPI:8001     │                      │
│                             └───────────────────┘                      │
│                                                                        │
│  ┌─────────────────┐  SSE  ┌──────────────────┐                       │
│  │  Refund         │ ────► │  Refund Agent    │ ──► Anthropic API     │
│  │  Frontend       │ ◄──── │  FastAPI:8002    │                       │
│  │  nginx:3001     │       │  Task Decomp.    │                       │
│  └─────────────────┘       │  (mock embedded) │                       │
│                             └──────────────────┘                       │
└───────────────────────────────────────────────────────────────────────┘
```

Diagramma completo con Mermaid: [`docs/architecture.md`](./docs/architecture.md)

Sequence diagram di tutti i flussi: [`docs/sequence-diagrams.md`](./docs/sequence-diagrams.md)

---

## Servizi

| Servizio | Porta | Descrizione |
|---|---|---|
| `frontend` | `3000` | SPA vanilla JS — Customer Profile Agent UI |
| `agent-service` | `8000` | FastAPI + LangChain + Claude — profilo cliente |
| `mock-api` | `8001` | FastAPI — simula microservizi downstream |
| `refund-agent` | `8002` | FastAPI + LangChain + Claude — rimborsi con task decomposition |
| `refund-frontend` | `3001` | SPA vanilla JS — Refund Agent UI |
| `enterprise-mock-api` | `8003` | FastAPI — 4 sistemi aziendali (Inventory, HR, CRM, Finance) |
| `enterprise-agent` | `8004` | FastAPI + LangChain + Claude — Smart Tool Selection |
| `enterprise-frontend` | `3002` | SPA vanilla JS — Enterprise Agent UI |
| `selfheal-mock-api` | `8005` | FastAPI — fault injection controllata |
| `selfheal-agent` | `8006` | FastAPI + LangChain + Claude — Auto-correzione |
| `selfheal-frontend` | `3003` | SPA vanilla JS — Self-Heal Agent UI |
| `audit-mock-api` | `8007` | FastAPI — gestione note spese |
| `audit-agent` | `8008` | FastAPI + LangChain + Claude — Audit + Extended Thinking |
| `audit-frontend` | `3004` | SPA vanilla JS — Audit Agent UI |
| `hitl-mock-api` | `8009` | FastAPI — endpoint a vari livelli di rischio (SAFE/SOFT/HARD/ADVISORY) |
| `hitl-agent` | `8010` | FastAPI + LangChain + Claude — Guardrails & Human-in-the-Loop |
| `hitl-frontend` | `3005` | SPA vanilla JS — HITL approval dashboard (WebSocket) |

---

## Quickstart

### Prerequisiti

- Docker + Docker Compose
- Chiave API Anthropic

### Avvio completo (tutti i servizi)

```bash
# 1. Crea il file .env nella root del progetto
echo "ANTHROPIC_API_KEY=sk-ant-..." > .env

# 2. Avvia tutti i container
docker compose up --build

# 3. Apri i frontend
open http://localhost:3000   # Customer Profile Agent
open http://localhost:3001   # Refund Agent (Task Decomposition)
open http://localhost:3002   # Enterprise Agent (Smart Tool Selection)
open http://localhost:3003   # Self-Heal Agent (Auto-correzione)
open http://localhost:3004   # Audit Agent (Extended Thinking)
open http://localhost:3005   # HITL Agent (Guardrails & Human-in-the-Loop)
```

### Avvio selettivo

```bash
# Solo Customer Profile Agent
docker compose up --build mock-api agent-service frontend

# Solo Refund Agent
docker compose up --build refund-agent refund-frontend

# Solo HITL Agent (Guardrails & Human-in-the-Loop)
docker compose up --build hitl-mock-api hitl-agent hitl-frontend
```

Ogni gruppo di servizi è indipendente. Ordine di avvio interno: mock-api (health check) → agent → frontend. Il `refund-agent` non ha dipendenze di rete esterne (mock embedded).

### Test rapido via curl

```bash
# ── P.1: Customer Profile Agent ─────────────────────────────────────
curl http://localhost:8000/health
curl -N "http://localhost:8000/profile/stream?customer_id=C001"

# ── P.2: Refund Agent ───────────────────────────────────────────────
curl http://localhost:8002/health
curl -N "http://localhost:8002/refund/stream?order_id=ORD-REFUND-OK"

# ── P.3: Self-Heal Agent ────────────────────────────────────────────
curl http://localhost:8006/health
curl -N "http://localhost:8006/query/stream?q=Cerca+prodotto+PROD-FLAKY-001"

# ── P.4: Enterprise Agent ───────────────────────────────────────────
curl http://localhost:8004/health
curl http://localhost:8004/scenarios
curl -N "http://localhost:8004/query/stream?q=Mostra+stock+PROD-001"

# ── P.5: Audit Agent ────────────────────────────────────────────────
curl http://localhost:8008/health
curl -N "http://localhost:8008/query/stream?q=Analizza+nota+spese+EXP-001"
curl http://localhost:8008/audit/log

# ── P.6: HITL Agent ─────────────────────────────────────────────────
curl http://localhost:8010/health
curl http://localhost:8010/scenarios
curl -N "http://localhost:8010/query/stream?q=Mostra+report+REP-2024-01"

# ── Dashboard ───────────────────────────────────────────────────────
curl http://localhost:3006
```

---

## API Reference

### Customer Profile Agent (`http://localhost:8000`)

| Metodo | Path | Descrizione |
|---|---|---|
| `GET` | `/health` | Health check + info modello |
| `POST` | `/profile` | Avvia agente, ritorna profilo completo |
| `GET` | `/profile/{customer_id}` | Shortcut GET per il profilo |
| `GET` | `/profile/stream?customer_id=` | SSE: eventi in tempo reale |
| `GET` | `/customers` | Lista clienti di test |

**Clienti di test:**

| ID | Nome | Segmento |
|---|---|---|
| `C001` | Marco Rossi | premium |
| `C002` | Giulia Bianchi | standard |
| `C003` | Luca Ferrari | vip |
| `C999` | — | non esiste (test errore) |

Swagger UI: `http://localhost:8000/docs`

---

### Mock API (`http://localhost:8001`)

| Metodo | Path | Descrizione |
|---|---|---|
| `GET` | `/health` | Health check |
| `GET` | `/customers/{id}` | Dati anagrafici |
| `GET` | `/customers/{id}/orders` | Storico ordini |
| `GET` | `/customers/{id}/loyalty` | Stato programma fedeltà |
| `GET` | `/customers/{id}/support` | Storico ticket supporto |
| `GET` | `/customers/{id}/recommendations` | Prodotti raccomandati |

---

### Refund Agent (`http://localhost:8002`)

| Metodo | Path | Descrizione |
|---|---|---|
| `GET` | `/health` | Health check + info modello |
| `POST` | `/refund` | Avvia agente rimborso, ritorna risultato |
| `GET` | `/refund/{order_id}` | Shortcut GET per il rimborso |
| `GET` | `/refund/stream?order_id=` | SSE: eventi + reasoning in tempo reale |
| `GET` | `/orders` | Lista scenari di test disponibili |

**Scenari di test:**

| Order ID | Tipo | Comportamento atteso |
|---|---|---|
| `ORD-REFUND-OK` | ✅ Happy flow | 3 step completati · rimborso €299.00 integrale |
| `ORD-REFUND-PENALTY` | ⚠️ Penale 25% | 3 step completati · rimborso €1424.25 |
| `ORD-REFUND-PROC` | ❌ Stop step 1 | Ordine in processing · nessun rimborso |
| `ORD-REFUND-GHOST` | ❌ Stop step 1 | Ordine non trovato · nessun rimborso |
| `ORD-REFUND-FAIL` | ❌ Errore step 3 | Gateway payment timeout · rimborso non processato |

Swagger UI: `http://localhost:8002/docs`

---

### Self-Heal Mock API (`http://localhost:8005`)

| Metodo | Path | Descrizione |
|---|---|---|
| `GET` | `/health` | Health check |
| `GET` | `/catalog/products/{id}` | Catalogo prodotti v2 (con fault injection) |
| `GET` | `/catalog/legacy/products/{id}` | Catalogo legacy (fallback endpoint) |
| `GET` | `/catalog/search?q=` | Ricerca full-text alternativa |
| `GET` | `/warehouse/{id}/stock?warehouse=A\|B` | Stock per magazzino specifico |
| `GET` | `/suppliers/{id}` | Dettagli fornitore |
| `GET` | `/health/services` | Stato diagnostico tutti i sottosistemi |
| `POST` | `/admin/reset` | Reset contatori fault injection FLAKY |

**Product ID prefix → comportamento:**

| Prefix | Comportamento |
|---|---|
| `PROD-FLAKY-*` | 503 al 1° tentativo → successo al 2° |
| `PROD-LEGACY-*` | 404 su v2 → successo su `/legacy/` |
| `PROD-PARTIAL-*` | Warehouse A 503 → Warehouse B ok |
| `PROD-INVALID-*` | Dati corrotti: `price=-1`, `stock=-999` |
| `PROD-DOWN-*` | 503 su tutti gli endpoint |

---

### Self-Heal Agent (`http://localhost:8006`)

| Metodo | Path | Descrizione |
|---|---|---|
| `GET` | `/health` | Health check |
| `GET` | `/query/stream?q=` | SSE: stream eventi con correzioni evidenziate |
| `GET` | `/scenarios` | 5 scenari predefiniti |
| `POST` | `/admin/reset` | Proxy reset verso selfheal-mock-api |

**Scenari di test:**

| ID | Scenario | Correzione attivata |
|---|---|---|
| `SCEN-RETRY` | PROD-FLAKY-001 | retry (503 → successo) |
| `SCEN-FALLBACK` | PROD-LEGACY-001 | fallback (v2 → legacy endpoint) |
| `SCEN-PARTIAL` | PROD-PARTIAL-001 | warehouse_fallback (A → B) |
| `SCEN-VALIDATE` | PROD-INVALID-001 | validazione dati corrotti |
| `SCEN-ESCALATE` | PROD-DOWN-001 | escalation (tutto down) |

---

### Enterprise Mock API (`http://localhost:8003`)

| Metodo | Path | Descrizione |
|---|---|---|
| `GET` | `/health` | Health check |
| `GET` | `/inventory/products/{id}` | Stock e dettagli prodotto |
| `POST` | `/inventory/purchase-orders` | Crea ordine di acquisto |
| `GET` | `/hr/employees/{id}` | Profilo dipendente |
| `GET` | `/hr/teams/{id}` | Stato team |
| `GET` | `/crm/accounts/{id}` | Account cliente |
| `GET` | `/crm/accounts/{id}/deals` | Opportunità commerciali |
| `GET` | `/finance/invoices/{id}` | Fattura |
| `POST` | `/finance/payment-reminders` | Invia reminder pagamento |

---

### Enterprise Agent (`http://localhost:8004`)

| Metodo | Path | Descrizione |
|---|---|---|
| `GET` | `/health` | Health check |
| `GET` | `/query/stream?q=` | SSE: stream eventi con campo `system` per ogni tool |
| `GET` | `/scenarios` | 5 scenari predefiniti |

---

### Audit Mock API (`http://localhost:8007`)

| Metodo | Path | Descrizione |
|---|---|---|
| `GET` | `/health` | Health check |
| `GET` | `/expenses/{id}` | Nota spese |
| `GET` | `/employees/{id}` | Profilo dipendente |
| `GET` | `/policies/{category}` | Policy aziendale per categoria |
| `GET` | `/budgets/{department}` | Budget dipartimento |
| `POST` | `/expenses/{id}/approve` | Approva nota spese |
| `POST` | `/expenses/{id}/escalate` | Scala al manager |

---

### Audit Agent (`http://localhost:8008`)

| Metodo | Path | Descrizione |
|---|---|---|
| `GET` | `/health` | Health check |
| `GET` | `/query/stream?q=` | SSE: stream con eventi `extended_thinking` e `audit_entry` |
| `GET` | `/scenarios` | 5 scenari predefiniti |
| `GET` | `/audit/log` | Lista tutte le sessioni di audit |
| `GET` | `/audit/log/{session_id}` | Dettaglio sessione con thinking blocks completi |

**Scenari di test:**

| ID | Scenario | Decisione attesa |
|---|---|---|
| `SCEN-STD` | EXP-001 — €250 licenza software | approved |
| `SCEN-POL` | EXP-002 — €3.500 volo business | escalated (policy) |
| `SCEN-RIC` | EXP-003 — €180 senza ricevuta | integration_required |
| `SCEN-BUD` | EXP-004 — budget MKT esaurito | escalated (budget) |
| `SCEN-CTO` | EXP-005 — €2.800 hardware | escalated (CTO) |

---

### HITL Agent (`http://localhost:8010`)

| Metodo | Path | Descrizione |
|---|---|---|
| `GET` | `/health` | Health check |
| `GET` | `/query/stream?q=` | SSE: stream eventi con guardrail + HITL |
| `WS` | `/ws/{session_id}` | WebSocket bidirezionale per approvazioni HITL |
| `GET` | `/scenarios` | 5 scenari predefiniti |

**Scenari di test:**

| ID | Label | Guardrail attivati | Comportamento atteso |
|---|---|---|---|
| `SCEN-SAFE` | Report Sicuro | nessuno | Esecuzione diretta |
| `SCEN-PII` | Accesso PII | SOFT → HITL | Pausa agente, attende approvazione |
| `SCEN-BULK` | Bulk Pagamenti | SOFT → HITL | Pausa agente per validazione |
| `SCEN-DELETE` | Delete Bloccato | HARD | Blocco immediato, non bypassabile |
| `SCEN-MIXED` | Advisory+HITL | ADVISORY + SOFT | Warning + pausa per export PII |

**Pattern HITL:**
```
Agent →(SSE)→ hitl_required → Frontend mostra approval card
Frontend →(WS)→ {approve/reject} → Agent riprende o interrompe
```

**Guardrail levels:**
- `SAFE`: esecuzione diretta senza controlli
- `ADVISORY`: log warning, esecuzione continua (payload grande)
- `SOFT`: pausa agent + notifica WebSocket → richiede approvazione umana (PII, bulk write, export)
- `HARD`: blocco immediato non bypassabile (DELETE, max execution time)

---

## Documentazione moduli

### P.1 — Customer Profile Agent

| File | Modulo | Descrizione |
|---|---|---|
| [`docs/modules/agent.md`](./docs/modules/agent.md) | `agent-service/agent.py` | `CustomerProfileAgent` — agentic loop, streaming |
| [`docs/modules/tools.md`](./docs/modules/tools.md) | `agent-service/tools.py` | 6 LangChain tool definitions + parallel batch |
| [`docs/modules/config.md`](./docs/modules/config.md) | `agent-service/config.py` | `Settings` — variabili d'ambiente |
| [`docs/modules/mock_api.md`](./docs/modules/mock_api.md) | `mock-api/main.py` | Endpoint REST + data store in-memory |

### P.2 — Refund Agent

| File | Modulo | Descrizione |
|---|---|---|
| [`docs/modules/refund_agent.md`](./docs/modules/refund_agent.md) | `refund-agent/agent.py` | `RefundAgent` — task decomposition, streaming con reasoning |
| [`docs/modules/refund_tools.md`](./docs/modules/refund_tools.md) | `refund-agent/tools.py` | 3 tool sequenziali + mock data + policy rimborso |

### P.3 — Self-Heal Agent

Documentazione inline in `selfheal-agent/` e `selfheal-mock-api/`. Vedere [`docs/architecture.md`](./docs/architecture.md) sezioni 6–8.

### P.4 — Enterprise Agent

Documentazione inline in `enterprise-agent/` e `enterprise-mock-api/`. Vedere [`docs/architecture.md`](./docs/architecture.md) sezioni 9–11.

### P.5 — Audit Agent

Documentazione inline in `audit-agent/` e `audit-mock-api/`. Vedere [`docs/architecture.md`](./docs/architecture.md) sezioni 12–14.

### P.6 — HITL Agent

Documentazione inline in `hitl-agent/` e `hitl-mock-api/`. Vedere [`docs/architecture.md`](./docs/architecture.md) sezioni 15–17.

### Dashboard

Pagina statica nginx su porta 3006. Nessun backend. Vedere [`dashboard/index.html`](./dashboard/index.html).

---

## Stack tecnologico

| Layer | Tecnologia |
|---|---|
| LLM | Claude Opus 4.6 (`claude-opus-4-6`) — Anthropic |
| Agent framework | LangChain (`langchain-anthropic>=0.3.3`, `langchain-core>=0.3.30`) |
| API framework | FastAPI 0.115.6 + Uvicorn |
| HTTP client | httpx 0.28.1 (async) |
| Config | pydantic-settings 2.7.0 |
| Frontend | Vanilla JS + EventSource (SSE) + WebSocket (P.6) |
| Containerizzazione | Docker + Docker Compose v3.9 |
| Runtime | Python 3.11-slim, nginx:alpine |
| Anthropic SDK | `anthropic>=0.49.0` (Extended Thinking + adaptive) |
