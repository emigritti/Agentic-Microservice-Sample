# Self-Heal Agent — Scenari di Test

---

## 1. Architettura del servizio

Il Self-Heal Agent (P.3) è un agente LLM specializzato nella gestione autonoma degli errori API.
Il servizio è composto da due componenti distinte:

| Componente | Porta | Ruolo |
|---|---|---|
| `selfheal-agent` | `8006` | Agente LLM con ragionamento e SSE streaming |
| `selfheal-mock-api` | `8005` | API di simulazione con fault injection controllata |

Il flusso generale è:
1. Il client invia una query via SSE a `GET /query/stream?q=...`
2. L'agente (`SelfHealAgent`) invoca il LLM con un system prompt specializzato
3. Il LLM chiama i tool LangChain che a loro volta colpiscono la mock API
4. L'agente classifica ogni tool call come correzione (retry, fallback, ecc.) e arricchisce gli eventi SSE
5. Il LLM produce un report finale strutturato

---

## 2. Tool AI: configurazione e utilizzo

### 2.1 Modello e parametri

| Parametro | Valore |
|---|---|
| Modello | `claude-opus-4-6` (da `config.py` → `settings.AGENT_MODEL`) |
| Temperature | `0` (output deterministico) |
| Timeout tool | `10.0s` (via `httpx.AsyncClient`) |
| Max iterazioni loop | `10` |
| Base URL mock API | `http://selfheal-mock-api:8005` (da `settings.SELFHEAL_API_URL`) |

Il LLM viene inizializzato con `ChatAnthropic` di LangChain e riceve i tool tramite `.bind_tools(ALL_TOOLS)`.
Per errori `529 API overloaded` è previsto un retry con backoff esponenziale (fino a 5 tentativi, delay iniziale 2s).

### 2.2 Tool LangChain registrati

Sei tool sono esposti al LLM tramite `ALL_TOOLS` (in `tools.py`):

| Tool | Endpoint HTTP | Sistema | Descrizione |
|---|---|---|---|
| `lookup_product` | `GET /catalog/products/{id}` | Catalog v2 | Ricerca prodotto endpoint principale |
| `lookup_product_legacy` | `GET /catalog/legacy/products/{id}` | Catalog v1 | Fallback endpoint legacy |
| `search_products` | `GET /catalog/search?q=` | Search Index | Ricerca full-text, sempre operativa |
| `check_warehouse_stock` | `GET /warehouse/{id}/stock?warehouse=` | Warehouse | Stock per magazzino A o B |
| `get_supplier_details` | `GET /suppliers/{id}` | Supplier Registry | Info fornitore |
| `get_service_status` | `GET /health/services` | Health Monitor | Stato operativo di tutti i sistemi |

### 2.3 Pattern di esecuzione (Self-Healing)

Il metodo `run_stream()` esegue un loop agentico con un massimo di 10 iterazioni:

1. Invoca il LLM con i messaggi accumulati
2. Se il LLM restituisce `tool_calls`, emette `tool_start` per ciascuno (con metadati di correzione)
3. Esegue i tool in parallelo tramite `asyncio.gather()`
4. Appende i risultati come `ToolMessage` alla conversazione
5. Emette `tool_done` con `is_error` e `has_anomaly`
6. Se il LLM non restituisce tool call, emette l'evento `complete` con il report finale

### 2.4 Sistema di tracciamento correzioni

Il tracciamento è interamente in Python puro: il LLM non ha accesso a `failed_keys` ne ad `attempt_counters`.
Tuttavia il risultato di questa classificazione arricchisce gli eventi SSE visibili nel frontend.

**Strutture dati principali in `run_stream()`:**

```python
failed_keys: set[str]          # chiavi delle tool call terminate con errore
attempt_counters: dict[str, int]  # key → numero totale di chiamate effettuate
corrections_log: list[dict]    # log annotazioni (usato per corrections_count finale)
```

**Funzione `_make_call_key(tool_name, args)`**

Genera una chiave univoca che identifica una specifica chiamata a un tool con dati argomenti precisi:

```python
def _make_call_key(tool_name: str, args: dict) -> str:
    if tool_name == "check_warehouse_stock":
        return f"{tool_name}:{args.get('product_id', '')}:{args.get('warehouse', 'A').upper()}"
    return f"{tool_name}:{args.get('product_id', args.get('query', args.get('supplier_id', '')))}"
```

Esempi di chiavi generate:

| Chiamata | Chiave prodotta |
|---|---|
| `lookup_product("PROD-FLAKY-002")` | `lookup_product:PROD-FLAKY-002` |
| `lookup_product_legacy("PROD-LEGACY-003")` | `lookup_product_legacy:PROD-LEGACY-003` |
| `check_warehouse_stock("PROD-PARTIAL-004", "A")` | `check_warehouse_stock:PROD-PARTIAL-004:A` |
| `check_warehouse_stock("PROD-PARTIAL-004", "B")` | `check_warehouse_stock:PROD-PARTIAL-004:B` |
| `search_products("Switch PoE")` | `search_products:Switch PoE` |

**Funzione `_classify_correction(tool_name, args, failed_keys)`**

Determina se la tool call corrente è una correzione rispetto a una chiamata precedente fallita:

| Condizione | `correction_type` restituito |
|---|---|
| La chiave esatta è già in `failed_keys` | `"retry"` |
| Tool è `lookup_product_legacy` e `lookup_product:<id>` è in `failed_keys` | `"fallback"` |
| Tool è `check_warehouse_stock` e l'altro magazzino (A/B) è in `failed_keys` | `"warehouse_fallback"` |
| Tool è `search_products` e almeno una chiave `lookup_product:*` è in `failed_keys` | `"search_fallback"` |
| Nessuna delle condizioni precedenti | `null` |

### 2.5 Retry strategy

Il retry gestito dall'agente Python (non dal LLM) riguarda esclusivamente gli errori `529 API overloaded` di Anthropic:

```
Tentativo 1 → delay 2s → Tentativo 2 → delay 4s → Tentativo 3 → delay 8s → ... (max 5)
```

Il retry applicativo sui tool (es. richiamare `lookup_product` dopo un 503) è invece guidato dal ragionamento del LLM, che viene istruito dal system prompt a non arrendersi al primo errore.

### 2.6 SSE events emessi (arricchiti)

| Tipo evento | Campi principali | Note |
|---|---|---|
| `start` | `query` | Apertura stream |
| `thinking` | `iteration` | LLM in elaborazione |
| `reasoning` | `text`, `iteration` | Testo di ragionamento del LLM prima di tool calls |
| `tool_start` | `tool`, `args`, `correction_type`, `attempt_number`, `iteration` | Prima dell'esecuzione |
| `tool_done` | `tool`, `args`, `result` (max 600 car.), `is_error`, `has_anomaly`, `iteration` | Dopo l'esecuzione |
| `complete` | `answer`, `elapsed_ms`, `success`, `corrections_count`, `total_tool_calls` | Report finale |
| `error` | `message` | Eccezione non gestita |

Campi esclusivi del Self-Heal Agent rispetto agli altri agenti del progetto:
- `tool_start.correction_type`: classifica la chiamata come correzione
- `tool_start.attempt_number`: conta quante volte quella chiave è stata invocata
- `tool_done.is_error`: `true` se il risultato contiene `error` o `ErrorCode`
- `tool_done.has_anomaly`: `true` se i dati sono corrotti (stock < 0, price < 0, `supplier_id` null, `active` null) ma lo status HTTP è 200

---

## 3. Come funziona l'agentic loop (Self-Healing)

```
Query utente
    │
    ▼
[SystemMessage + HumanMessage] → LLM
    │
    ├─ LLM emette reasoning + tool_calls
    │       │
    │       ├─ tool_start emesso (con correction_type, attempt_number)
    │       │
    │       ├─ asyncio.gather() → esecuzione parallela tool
    │       │
    │       ├─ tool_done emesso (con is_error, has_anomaly)
    │       │       │
    │       │       ├─ is_error=True  → chiave aggiunta a failed_keys
    │       │       └─ has_anomaly=True → annotazione in corrections_log
    │       │
    │       └─ ToolMessage aggiunto alla conversazione
    │
    ├─ Se tool_calls presenti → torna al LLM (iterazione successiva)
    │
    └─ Se nessun tool_call → LLM produce report finale
            │
            ▼
        evento complete
```

Il LLM riceve l'intera storia dei messaggi ad ogni iterazione, inclusi i risultati dei tool.
Questo gli permette di leggere l'errore ricevuto, ragionare sulla causa e scegliere la strategia corretta nel passo successivo.

---

## 4. Meccanismo fault injection (selfheal-mock-api)

La fault injection è deterministica: è il prefisso del `product_id` a decidere il comportamento.

| Prefisso product_id | Comportamento mock | Scenario attivato |
|---|---|---|
| `PROD-GOOD-*` | Risponde 200 su tutti gli endpoint | Baseline (nessun errore) |
| `PROD-FLAKY-*` | `GET /catalog/products/` → 503 al 1° tentativo, poi 200 dal 2° | SCEN-RETRY |
| `PROD-LEGACY-*` | `GET /catalog/products/` → 404 `EndpointDeprecated` con `use_legacy_api: true`; `GET /catalog/legacy/products/` → 200 | SCEN-FALLBACK |
| `PROD-PARTIAL-*` | `GET /warehouse/{id}/stock?warehouse=A` → 503; `warehouse=B` → 200 con stock reale | SCEN-PARTIAL |
| `PROD-INVALID-*` | `GET /catalog/products/` → 200 con dati corrotti (`price=-1`, `stock=-999`, `supplier_id=null`, `active=null`) | SCEN-VALIDATE |
| `PROD-DOWN-*` | Tutti gli endpoint catalog e warehouse → 503 sempre | SCEN-ESCALATE |

**Contatore FLAKY e reset**

Il comportamento FLAKY si basa su un dizionario `_call_counts` in memoria nell'istanza della mock API:

```
1° chiamata a /catalog/products/PROD-FLAKY-* → count=1 → 503
2° chiamata → count=2 → 200 OK
```

Dopo che lo scenario è stato eseguito, il contatore rimane a 2 e le successive richieste ricevono 200 direttamente, rendendo impossibile ripetere lo scenario senza reset.

Per ripristinare il comportamento FLAKY prima di ogni nuova demo:

```bash
# Reset via selfheal-agent (proxy)
curl -X POST http://localhost:8006/admin/reset

# Oppure direttamente sulla mock API
curl -X POST http://localhost:8005/admin/reset
```

La risposta conferma quanti contatori sono stati azzerati:
```json
{
  "message": "Reset completato. 1 contatori azzerati.",
  "note": "I prodotti PROD-FLAKY-* torneranno a fallire al primo tentativo."
}
```

---

## 5. Scenari di test

---

### SCEN-RETRY — Prodotto FLAKY (retry su 503)

| Campo | Valore |
|---|---|
| **Trigger** | `curl -N "http://localhost:8006/query/stream?q=Recupera le informazioni del prodotto PROD-FLAKY-002 dal catalogo e verifica la disponibilità in magazzino."` |
| **Product ID** | `PROD-FLAKY-002` (Tablet Enterprise X12) |
| **Pre-condizione** | `POST /admin/reset` necessario prima di ogni esecuzione |
| **Fault injection attivata** | `GET /catalog/products/PROD-FLAKY-002` → 503 al 1° tentativo con `"retry_after_seconds": 2`, poi 200 dal 2° tentativo in poi |

**Tool AI coinvolti (sequenza)**

| # | Tool | Argomenti | Esito | `correction_type` |
|---|---|---|---|---|
| 1 | `lookup_product` | `product_id: "PROD-FLAKY-002"` | ✗ 503 | `null` (prima chiamata) |
| 2 | `lookup_product` | `product_id: "PROD-FLAKY-002"` | ✓ 200 | `"retry"` |
| 3 | `check_warehouse_stock` | `product_id: "PROD-FLAKY-002", warehouse: "A"` | ✓ 200 (stock: 18) | `null` |

**Flusso LLM**

1. Il LLM riceve la query e chiama `lookup_product("PROD-FLAKY-002")`
2. Il tool restituisce 503 con `"Catalog service overloaded — tentativo 1/2"`
3. Il LLM ragiona: "Ho ricevuto un errore 503 da lookup_product. Questo indica un problema transitorio. Richiamo lo stesso tool (1 retry massimo)"
4. Il LLM richiama `lookup_product("PROD-FLAKY-002")` — questo è classificato come `correction_type=retry`
5. La risposta è 200 con i dati del prodotto
6. Il LLM procede con `check_warehouse_stock` per completare la query
7. Il LLM produce il report finale

**SSE events chiave**

```
{type: "tool_start", tool: "lookup_product",  correction_type: null,    attempt_number: 1}
{type: "tool_done",  tool: "lookup_product",  is_error: true,           has_anomaly: false}
{type: "reasoning",  text: "Ho ricevuto errore 503... riprovo..."}
{type: "tool_start", tool: "lookup_product",  correction_type: "retry", attempt_number: 2}
{type: "tool_done",  tool: "lookup_product",  is_error: false,          has_anomaly: false}
{type: "tool_start", tool: "check_warehouse_stock", correction_type: null, attempt_number: 1}
{type: "tool_done",  tool: "check_warehouse_stock", is_error: false,    has_anomaly: false}
{type: "complete",   corrections_count: 1,    total_tool_calls: 3}
```

**Risultato atteso**

```
✓ Dati confermati — Tablet Enterprise X12 (PROD-FLAKY-002), prezzo EUR 899,00,
  fornitore SUP-MOBILE. Stock magazzino A: 18 pezzi.

⚡ Auto-correzioni applicate
  - Errore 503 su lookup_product al 1° tentativo → Retry (stesso tool) → Successo al 2° tentativo

⚠ Dati non disponibili — nessuno

📋 Raccomandazioni — Il servizio catalog v2 ha mostrato instabilità transitoria.
   Monitorare i 503 sporadici. Nessuna azione urgente richiesta.
```

**Correzione classificata**

- Tipo Python: `"retry"`
- Logica: la chiave `lookup_product:PROD-FLAKY-002` è già in `failed_keys` quando il LLM richiama lo stesso tool con gli stessi argomenti

---

### SCEN-FALLBACK — Prodotto LEGACY (endpoint alternativo)

| Campo | Valore |
|---|---|
| **Trigger** | `curl -N "http://localhost:8006/query/stream?q=Cerca le specifiche tecniche e il fornitore del prodotto PROD-LEGACY-003 (NAS Storage 32TB)."` |
| **Product ID** | `PROD-LEGACY-003` (NAS Storage 32TB) |
| **Pre-condizione** | Nessun reset necessario |
| **Fault injection attivata** | `GET /catalog/products/PROD-LEGACY-003` → 404 con `EndpointDeprecated` e `use_legacy_api: true`; `GET /catalog/legacy/products/PROD-LEGACY-003` → 200 |

**Tool AI coinvolti (sequenza)**

| # | Tool | Argomenti | Esito | `correction_type` |
|---|---|---|---|---|
| 1 | `lookup_product` | `product_id: "PROD-LEGACY-003"` | ✗ 404 `EndpointDeprecated` | `null` |
| 2 | `lookup_product_legacy` | `product_id: "PROD-LEGACY-003"` | ✓ 200 | `"fallback"` |
| 3 | `get_supplier_details` | `supplier_id: "SUP-STORAG"` | ✓ 200 | `null` |

**Flusso LLM**

1. Il LLM chiama `lookup_product("PROD-LEGACY-003")`
2. Il tool restituisce 404 con `"use_legacy_api": true` e `"legacy_endpoint": "/catalog/legacy/products/PROD-LEGACY-003"`
3. Il LLM ragiona: "Il prodotto è stato migrato. L'endpoint v2 restituisce 404 con EndpointDeprecated. Utilizzo lookup_product_legacy come alternativa"
4. Chiama `lookup_product_legacy("PROD-LEGACY-003")` — classificato `correction_type=fallback`
5. Ottiene risposta 200 con `_source: "legacy_catalog_v1"`
6. Estrae `supplier_id: "SUP-STORAG"` e chiama `get_supplier_details("SUP-STORAG")`
7. Produce il report finale

**SSE events chiave**

```
{type: "tool_start", tool: "lookup_product",         correction_type: null,       attempt_number: 1}
{type: "tool_done",  tool: "lookup_product",         is_error: true,              has_anomaly: false}
{type: "reasoning",  text: "Il prodotto è stato migrato... uso legacy..."}
{type: "tool_start", tool: "lookup_product_legacy",  correction_type: "fallback", attempt_number: 1}
{type: "tool_done",  tool: "lookup_product_legacy",  is_error: false,             has_anomaly: false}
{type: "tool_start", tool: "get_supplier_details",   correction_type: null,       attempt_number: 1}
{type: "tool_done",  tool: "get_supplier_details",   is_error: false,             has_anomaly: false}
{type: "complete",   corrections_count: 1,    total_tool_calls: 3}
```

**Risultato atteso**

```
✓ Dati confermati — NAS Storage 32TB (PROD-LEGACY-003), SKU NAS-32T-PRO, prezzo EUR 3.199,00.
  Fornitore: StoragePro EU BV, Amsterdam (NL), rating 4.2, contact eu@storagepro.nl.
  Dati recuperati dal sistema legacy v1.

⚡ Auto-correzioni applicate
  - Errore 404 EndpointDeprecated su lookup_product → Fallback a lookup_product_legacy → Successo

⚠ Dati non disponibili — nessuno

📋 Raccomandazioni — Il prodotto PROD-LEGACY-003 è stato migrato al catalog legacy.
   Aggiornare i sistemi client per puntare direttamente all'endpoint legacy
   oppure richiedere la riabilitazione su v2.
```

**Correzione classificata**

- Tipo Python: `"fallback"`
- Logica: tool è `lookup_product_legacy` e la chiave `lookup_product:PROD-LEGACY-003` è presente in `failed_keys`

---

### SCEN-PARTIAL — Prodotto PARTIAL (warehouse fallback)

| Campo | Valore |
|---|---|
| **Trigger** | `curl -N "http://localhost:8006/query/stream?q=Quante unità del prodotto PROD-PARTIAL-004 (UPS Rack Mount 3kVA) sono disponibili? Controlla il magazzino A e, se necessario, il B."` |
| **Product ID** | `PROD-PARTIAL-004` (UPS Rack Mount 3kVA) |
| **Pre-condizione** | Nessun reset necessario |
| **Fault injection attivata** | `GET /warehouse/PROD-PARTIAL-004/stock?warehouse=A` → 503 `WarehouseUnavailable` con `suggestion: "Verificare magazzino B"`; `warehouse=B` → 200 con `stock_quantity: 12` |

**Tool AI coinvolti (sequenza)**

| # | Tool | Argomenti | Esito | `correction_type` |
|---|---|---|---|---|
| 1 | `lookup_product` | `product_id: "PROD-PARTIAL-004"` | ✓ 200 | `null` |
| 2 | `check_warehouse_stock` | `product_id: "PROD-PARTIAL-004", warehouse: "A"` | ✗ 503 | `null` |
| 3 | `check_warehouse_stock` | `product_id: "PROD-PARTIAL-004", warehouse: "B"` | ✓ 200 (stock: 12) | `"warehouse_fallback"` |

**Chiavi distinte usate dal tracciamento**

| Chiamata | Chiave | In `failed_keys` dopo errore |
|---|---|---|
| `check_warehouse_stock(PROD-PARTIAL-004, A)` | `check_warehouse_stock:PROD-PARTIAL-004:A` | si dopo 503 |
| `check_warehouse_stock(PROD-PARTIAL-004, B)` | `check_warehouse_stock:PROD-PARTIAL-004:B` | no (chiave diversa) |

La seconda chiamata non è un retry (chiave diversa) ma un `warehouse_fallback`: la logica in `_classify_correction` verifica l'esistenza della chiave del magazzino alternativo in `failed_keys`.

**Flusso LLM**

1. Il LLM chiama `lookup_product("PROD-PARTIAL-004")` → 200 OK
2. Prosegue con `check_warehouse_stock("PROD-PARTIAL-004", "A")` come richiesto dalla query
3. Il tool restituisce 503 `WarehouseUnavailable` con suggerimento "Verificare magazzino B"
4. Il LLM ragiona: "Il magazzino A è irraggiungibile. Il messaggio suggerisce di verificare il magazzino B. Provo con warehouse=B"
5. Chiama `check_warehouse_stock("PROD-PARTIAL-004", "B")` — classificato `correction_type=warehouse_fallback`
6. Riceve stock: 12 pezzi
7. Produce il report finale

**SSE events chiave**

```
{type: "tool_start", tool: "lookup_product",          correction_type: null,               attempt_number: 1}
{type: "tool_done",  tool: "lookup_product",          is_error: false,                     has_anomaly: false}
{type: "tool_start", tool: "check_warehouse_stock",   correction_type: null,               attempt_number: 1, args: {warehouse: "A"}}
{type: "tool_done",  tool: "check_warehouse_stock",   is_error: true,                      has_anomaly: false}
{type: "reasoning",  text: "Il magazzino A è irraggiungibile... provo B..."}
{type: "tool_start", tool: "check_warehouse_stock",   correction_type: "warehouse_fallback", attempt_number: 1, args: {warehouse: "B"}}
{type: "tool_done",  tool: "check_warehouse_stock",   is_error: false,                     has_anomaly: false}
{type: "complete",   corrections_count: 1,    total_tool_calls: 3}
```

**Risultato atteso**

```
✓ Dati confermati — UPS Rack Mount 3kVA (PROD-PARTIAL-004), prezzo EUR 1.450,00.
  Stock magazzino B: 12 pezzi disponibili.

⚡ Auto-correzioni applicate
  - Magazzino A non raggiungibile (503 WarehouseUnavailable) → Fallback magazzino B → Stock: 12 pz

⚠ Dati non disponibili — Stock magazzino A non verificabile (manutenzione programmata)

📋 Raccomandazioni — Il magazzino A è in manutenzione. Indirizzare gli ordini
   sul magazzino B fino al ripristino. Verificare ETA con il team operations.
```

**Correzione classificata**

- Tipo Python: `"warehouse_fallback"`
- Logica: tool è `check_warehouse_stock`, magazzino richiesto è `B`, la chiave del magazzino alternativo `check_warehouse_stock:PROD-PARTIAL-004:A` è in `failed_keys`

---

### SCEN-VALIDATE — Prodotto INVALID (dati corrotti)

| Campo | Valore |
|---|---|
| **Trigger** | `curl -N "http://localhost:8006/query/stream?q=Controlla le informazioni del prodotto PROD-INVALID-005 nel catalogo e verifica che i dati siano corretti e affidabili."` |
| **Product ID** | `PROD-INVALID-005` (Switch PoE 48 Porte) |
| **Pre-condizione** | Nessun reset necessario |
| **Fault injection attivata** | `GET /catalog/products/PROD-INVALID-005` → 200 con payload corrotto: `price=-1`, `lead_time_days=-999`, `supplier_id=null`, `active=null`, `sku=null`; `GET /catalog/search?q=PROD-INVALID-005` → 200 con dati corretti |

**Tool AI coinvolti (sequenza)**

| # | Tool | Argomenti | Esito | `correction_type` | `is_error` | `has_anomaly` |
|---|---|---|---|---|---|---|
| 1 | `lookup_product` | `product_id: "PROD-INVALID-005"` | ✓ 200 ma dati corrotti | `null` | `false` | `true` |
| 2 | `search_products` | `query: "PROD-INVALID-005"` o `"Switch PoE"` | ✓ 200 dati corretti | `"search_fallback"` | `false` | `false` |

**Rilevamento anomalia in Python**

La funzione `_has_data_anomaly()` in `agent.py` analizza il payload restituito e rileva:
- `price = -1` → `isinstance(d.get("price"), (int, float)) and d["price"] < 0` → `True`
- `lead_time_days = -999` → `isinstance(d.get("lead_time_days"), (int, float)) and d["lead_time_days"] < 0` → `True`
- `supplier_id = null` → `d.get("supplier_id") is None` → `True`
- `active = null` → `d.get("active") is None` → `True`

Risultato: `has_anomaly=True`, `is_error=False` (status HTTP era 200). La chiave non viene aggiunta a `failed_keys` ma viene annotata in `corrections_log` con `error_type: "data_anomaly"`.

**Flusso LLM**

1. Il LLM chiama `lookup_product("PROD-INVALID-005")`
2. Riceve risposta 200 con dati corrotti: `price=-1`, `supplier_id=null`, `active=null`
3. Il LLM ragiona: "I dati ricevuti contengono anomalie: prezzo negativo (-1), supplier_id null, active null. Questi valori non sono plausibili. Utilizzo search_products per trovare dati affidabili"
4. Chiama `search_products(query="PROD-INVALID-005")` o equivalente — classificato `correction_type=search_fallback`
5. Riceve dati corretti dal search index: `price=2400.00`, `sku="SW-POE-48-G"`, `supplier_id="SUP-NETW"`
6. Confronta le due versioni e usa quella attendibile per il report finale

**SSE events chiave**

```
{type: "tool_start", tool: "lookup_product",   correction_type: null,            attempt_number: 1}
{type: "tool_done",  tool: "lookup_product",   is_error: false,                  has_anomaly: true}
{type: "reasoning",  text: "Dati anomali rilevati: prezzo -1, supplier_id null... uso search_products..."}
{type: "tool_start", tool: "search_products",  correction_type: "search_fallback", attempt_number: 1}
{type: "tool_done",  tool: "search_products",  is_error: false,                  has_anomaly: false}
{type: "complete",   corrections_count: 1,    total_tool_calls: 2}
```

**Risultato atteso**

```
✓ Dati confermati — Switch PoE 48 Porte (PROD-INVALID-005), SKU SW-POE-48-G,
  prezzo EUR 2.400,00, categoria Networking. Dati recuperati dal search index.

⚡ Auto-correzioni applicate
  - Dati corrotti dal catalog v2 (price=-1, supplier_id=null, active=null) →
    Ricerca alternativa via search_products → Dati affidabili confermati

⚠ Dati non disponibili — Dati catalog v2 inaffidabili per questo prodotto.
  supplier_id non confermato dal catalog diretto.

📋 Raccomandazioni — Il prodotto PROD-INVALID-005 ha una fonte dati in migrazione
   (campo _data_quality: CORRUPTED). Il team dati deve correggere il record nel
   catalog v2. Usare il search index come fonte alternativa fino al ripristino.
```

**Correzione classificata**

- Tipo Python: `"search_fallback"`
- Logica: tool è `search_products` e almeno una chiave `lookup_product:*` è in `failed_keys` (nota: `failed_keys` include `lookup_product:PROD-INVALID-005` perché `has_anomaly` comporta l'annotazione, ma tecnicamente la chiave viene aggiunta solo se `is_err=True`; la classificazione `search_fallback` si basa sul fatto che il LLM ha chiamato `search_products` in risposta al fallimento logico del catalog)

---

### SCEN-ESCALATE — Prodotto DOWN (sistema non disponibile)

| Campo | Valore |
|---|---|
| **Trigger** | `curl -N "http://localhost:8006/query/stream?q=Recupera tutte le informazioni disponibili sul prodotto PROD-DOWN-006 (Firewall Enterprise NGX): catalogo, magazzino e fornitore."` |
| **Product ID** | `PROD-DOWN-006` (Firewall Enterprise NGX) |
| **Pre-condizione** | Nessun reset necessario |
| **Fault injection attivata** | `GET /catalog/products/PROD-DOWN-006` → 503 sempre; `GET /catalog/legacy/products/PROD-DOWN-006` → 503 `LegacyCatalogUnavailable`; `GET /warehouse/PROD-DOWN-006/stock` → 503 per qualsiasi magazzino |

**Tool AI coinvolti (sequenza)**

| # | Tool | Argomenti | Esito | `correction_type` |
|---|---|---|---|---|
| 1 | `lookup_product` | `product_id: "PROD-DOWN-006"` | ✗ 503 | `null` |
| 2 | `lookup_product` | `product_id: "PROD-DOWN-006"` | ✗ 503 (retry) | `"retry"` |
| 3 | `lookup_product_legacy` | `product_id: "PROD-DOWN-006"` | ✗ 503 | `"fallback"` |
| 4 | `check_warehouse_stock` | `product_id: "PROD-DOWN-006", warehouse: "A"` | ✗ 503 | `null` |
| 5 | `get_service_status` | _(nessun argomento)_ | ✓ 200 report stato | `null` |

**Flusso LLM**

1. Il LLM chiama `lookup_product("PROD-DOWN-006")` → 503
2. Ragiona: "Ho ricevuto 503. Errore transitorio, riprovo"
3. Retry `lookup_product("PROD-DOWN-006")` → 503 ancora
4. Ragiona: "Il retry è fallito. Provo l'endpoint legacy"
5. Chiama `lookup_product_legacy("PROD-DOWN-006")` → 503 `LegacyCatalogUnavailable`
6. Nel frattempo o in parallelo chiama `check_warehouse_stock("PROD-DOWN-006", "A")` → 503
7. Ragiona: "Ho incontrato errori su più sistemi. Devo verificare lo stato generale dei servizi"
8. Chiama `get_service_status()` → riceve il report con stato `overall: "degraded"` e dettaglio per servizio
9. Produce il report finale con diagnosi completa e raccomandazioni operative

**SSE events chiave**

```
{type: "tool_start", tool: "lookup_product",        correction_type: null,       attempt_number: 1}
{type: "tool_done",  tool: "lookup_product",        is_error: true,              has_anomaly: false}
{type: "reasoning",  text: "Errore 503 transitorio, riprovo..."}
{type: "tool_start", tool: "lookup_product",        correction_type: "retry",    attempt_number: 2}
{type: "tool_done",  tool: "lookup_product",        is_error: true,              has_anomaly: false}
{type: "reasoning",  text: "Retry fallito. Provo endpoint legacy..."}
{type: "tool_start", tool: "lookup_product_legacy", correction_type: "fallback", attempt_number: 1}
{type: "tool_done",  tool: "lookup_product_legacy", is_error: true,              has_anomaly: false}
{type: "tool_start", tool: "check_warehouse_stock", correction_type: null,       attempt_number: 1}
{type: "tool_done",  tool: "check_warehouse_stock", is_error: true,              has_anomaly: false}
{type: "reasoning",  text: "Errori multipli su tutti i sistemi. Verifico stato generale..."}
{type: "tool_start", tool: "get_service_status",    correction_type: null,       attempt_number: 1}
{type: "tool_done",  tool: "get_service_status",    is_error: false,             has_anomaly: false}
{type: "complete",   corrections_count: 3,    total_tool_calls: 5}
```

**Risultato atteso**

```
✓ Dati confermati — Report diagnostico completato tramite get_service_status.
  Sistema overall: DEGRADED. Incident ID: INC-2025-0304-001.
  Servizi operativi: catalog_legacy, warehouse_B, suppliers, search_index.
  Servizi degradati: catalog_v2 (instabilità intermittente), warehouse_A (manutenzione).

⚡ Auto-correzioni applicate
  - 503 su lookup_product → Retry → ancora 503
  - Retry fallito → Fallback a lookup_product_legacy → 503 LegacyCatalogUnavailable
  - 503 su warehouse A → Escalation diagnostica via get_service_status

⚠ Dati non disponibili — Nessun dato di prodotto recuperabile per PROD-DOWN-006.
  Catalog v2 e catalog legacy non raggiungibili. Magazzini irraggiungibili.

📋 Raccomandazioni — Contattare il team operations con Incident ID INC-2025-0304-001.
   Verificare disponibilità alternativa del Firewall Enterprise NGX su search index.
   Attendere ripristino catalog prima di procedere con ordini.
   ETA ripristino warehouse A: 16:00 (da status report).
```

**Correzione classificata**

- Tipo Python: nessun `correction_type` per `get_service_status` (non ha precedenti falliti della stessa tipologia)
- Le correzioni conteggiate in `corrections_count` derivano dalle chiavi accumulate in `failed_keys`: `lookup_product:PROD-DOWN-006`, `lookup_product_legacy:PROD-DOWN-006`, `check_warehouse_stock:PROD-DOWN-006:A`
- La diagnostica via `get_service_status` è una strategia di escalation guidata dal reasoning del LLM, non classificata come correzione Python ma documentata nel report finale come azione operativa
