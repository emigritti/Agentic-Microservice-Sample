# Modulo: `agent-service/tools.py`

Definisce i sei LangChain tool che l'agente può invocare. Ogni tool è una funzione Python asincrona decorata con `@tool` che esegue una chiamata HTTP verso il Mock API service.

---

## Helper: `make_client`

```python
def make_client() -> httpx.AsyncClient
```

Factory che crea un client HTTP asincrono preconfigurato.

**Configurazione:**
- `base_url`: valore di `settings.MOCK_API_URL` (default `http://mock-api:8001`)
- `timeout`: 10 secondi

Usato da ogni tool come context manager (`async with make_client() as client`).

---

## Tool 1: `get_customer_info`

```python
@tool
async def get_customer_info(customer_id: str) -> dict
```

Recupera le informazioni anagrafiche base di un cliente.

**Parametri:**

| Parametro | Tipo | Descrizione |
|---|---|---|
| `customer_id` | `str` | ID cliente (es. `"C001"`) |

**Chiama:** `GET /customers/{customer_id}`

**Risposta in caso di successo:**

```json
{
  "id": "C001",
  "name": "Marco Rossi",
  "email": "marco.rossi@email.it",
  "phone": "+39 338 1234567",
  "segment": "premium",
  "since": "2019-03-15"
}
```

**Risposta in caso di errore:**

| Scenario | Risposta |
|---|---|
| Cliente non trovato (404) | `{"error": "Cliente {id} non trovato"}` |
| Errore HTTP generico | `{"error": "Errore API: {status_code}"}` |
| Servizio non raggiungibile | `{"error": "Servizio non raggiungibile: {details}"}` |

**Utilizzo nell'agente:** deve essere il **primo tool chiamato**. Il system prompt istruisce l'agente a fermarsi se questo tool ritorna un errore.

---

## Tool 2: `get_order_history`

```python
@tool
async def get_order_history(customer_id: str, limit: int = 5) -> dict
```

Recupera lo storico ordini di un cliente.

**Parametri:**

| Parametro | Tipo | Default | Descrizione |
|---|---|---|---|
| `customer_id` | `str` | — | ID cliente |
| `limit` | `int` | `5` | Numero massimo di ordini da restituire |

**Chiama:** `GET /customers/{customer_id}/orders?limit={limit}`

**Risposta in caso di successo:**

```json
{
  "customer_id": "C001",
  "total": 3,
  "orders": [
    {"id": "ORD-2025-001", "date": "2025-01-15", "total": 412.00, "status": "shipped", "items": 5},
    ...
  ]
}
```

**Utilizzo nell'agente:** usato come **fallback** se `fetch_customer_data_parallel` fallisce sulla parte `orders`. Normalmente non viene chiamato direttamente.

---

## Tool 3: `get_loyalty_status`

```python
@tool
async def get_loyalty_status(customer_id: str) -> dict
```

Recupera lo stato del programma fedeltà del cliente.

**Parametri:**

| Parametro | Tipo | Descrizione |
|---|---|---|
| `customer_id` | `str` | ID cliente |

**Chiama:** `GET /customers/{customer_id}/loyalty`

**Risposta in caso di successo:**

```json
{
  "customer_id": "C001",
  "points": 1250,
  "tier": "Gold",
  "redeem_available": 250,
  "next_tier": "Platinum",
  "points_needed": 750
}
```

**Tier possibili:** `Bronze`, `Silver`, `Gold`, `Platinum`

**Utilizzo nell'agente:** fallback per la parte `loyalty` di `fetch_customer_data_parallel`.

---

## Tool 4: `get_support_history`

```python
@tool
async def get_support_history(customer_id: str) -> dict
```

Recupera lo storico ticket di supporto del cliente.

**Parametri:**

| Parametro | Tipo | Descrizione |
|---|---|---|
| `customer_id` | `str` | ID cliente |

**Chiama:** `GET /customers/{customer_id}/support`

**Risposta in caso di successo:**

```json
{
  "customer_id": "C001",
  "total_tickets": 2,
  "open_tickets": 0,
  "avg_rating": 4.5,
  "tickets": [
    {"id": "TKT-001", "date": "2024-10-15", "subject": "Ritardo spedizione", "status": "closed", "rating": 4},
    ...
  ]
}
```

**Utilizzo nell'agente:** fallback per la parte `support` di `fetch_customer_data_parallel`.

---

## Tool 5: `get_product_recommendations`

```python
@tool
async def get_product_recommendations(customer_id: str) -> dict
```

Recupera i prodotti raccomandati per il cliente basandosi sul suo segmento.

**Parametri:**

| Parametro | Tipo | Descrizione |
|---|---|---|
| `customer_id` | `str` | ID cliente |

**Chiama:** `GET /customers/{customer_id}/recommendations`

**Risposta in caso di successo:**

```json
{
  "customer_id": "C001",
  "segment": "premium",
  "recommendations": [
    {"id": "PROD-A", "name": "Smartwatch Pro X", "price": 299.00, "score": 0.92},
    {"id": "PROD-B", "name": "Auricolari Wireless Elite", "price": 189.00, "score": 0.88}
  ]
}
```

**Utilizzo nell'agente:** chiamato come **step finale** (dopo aver raccolto tutti i dati), per completare il profilo con i prodotti suggeriti.

---

## Tool 6: `fetch_customer_data_parallel`

```python
@tool
async def fetch_customer_data_parallel(customer_id: str) -> dict
```

Tool "batch" che esegue in parallelo le chiamate a ordini, loyalty e supporto.

**Parametri:**

| Parametro | Tipo | Descrizione |
|---|---|---|
| `customer_id` | `str` | ID cliente |

**Implementazione interna:**

```python
orders, loyalty, support = await asyncio.gather(
    fetch_orders(),
    fetch_loyalty(),
    fetch_support(),
    return_exceptions=True  # non propaga eccezioni — le cattura
)
```

**Risposta:**

```json
{
  "orders":  { ...stessa struttura di get_order_history... },
  "loyalty": { ...stessa struttura di get_loyalty_status... },
  "support": { ...stessa struttura di get_support_history... }
}
```

**Risposta con errori parziali:**

```json
{
  "orders":  {"error": "orders failed"},
  "loyalty": {"points": 1250, "tier": "Gold", ...},
  "support": {"total_tickets": 2, ...}
}
```

Le eccezioni sollevate da `asyncio.gather` (con `return_exceptions=True`) vengono convertite in `{"error": str(exception)}` — il tool non fallisce mai completamente.

**Vantaggi rispetto ai tool singoli:**
- 3 chiamate HTTP in parallelo → latenza = max(t_orders, t_loyalty, t_support) invece di t_orders + t_loyalty + t_support
- 1 sola iterazione dell'agentic loop invece di 3
- Risparmio di token LLM (meno messaggi nella conversazione)

---

## Lista `ALL_TOOLS`

```python
ALL_TOOLS = [
    get_customer_info,            # step 1 — obbligatorio
    fetch_customer_data_parallel, # step 2 — batch preferito
    get_product_recommendations,  # step 3 — raccomandazioni finali
    # Fallback singoli:
    get_order_history,
    get_loyalty_status,
    get_support_history,
]
```

L'ordine nella lista influenza come Claude descrive i tool nel proprio contesto. I tool più importanti sono messi per primi. Lo schema di ogni tool (nome, descrizione, parametri) viene estratto da LangChain tramite le docstring e le type annotation.

---

## Gestione degli errori nei tool

Tutti i tool seguono il pattern:

```python
try:
    resp = await client.get(path)
    resp.raise_for_status()
    return resp.json()
except httpx.HTTPStatusError as e:
    return {"error": f"Errore {tipo}: {e.response.status_code}"}
except httpx.RequestError:
    return {"error": "Servizio {tipo} non raggiungibile"}
```

**Importante:** i tool **non sollevano mai eccezioni** verso l'agente — restituiscono sempre un dict, anche in caso di errore. È responsabilità del LLM interpretare il campo `error` e decidere come proseguire (fallback o stop).
