# Modulo: `mock-api/main.py`

Microservizio FastAPI che simula i sistemi downstream (CRM, OMS, Loyalty, Ticketing, Recommendation Engine). Esposto sulla porta `8001`.

---

## Data Store in-memory

Tutti i dati sono dizionari Python statici definiti a livello di modulo. Non è presente alcun database.

### `CUSTOMERS`

```python
CUSTOMERS: dict[str, dict]
```

Mappa `customer_id → dati anagrafici`.

| ID | Nome | Segmento |
|---|---|---|
| `C001` | Marco Rossi | `premium` |
| `C002` | Giulia Bianchi | `standard` |
| `C003` | Luca Ferrari | `vip` |

Struttura di ogni record:

```python
{
    "id": str,        # es. "C001"
    "name": str,
    "email": str,
    "phone": str,
    "segment": str,   # "premium" | "standard" | "vip"
    "since": str      # ISO date "YYYY-MM-DD"
}
```

---

### `ORDERS`

```python
ORDERS: dict[str, list[dict]]
```

Mappa `customer_id → lista ordini`.

Struttura di ogni ordine:

```python
{
    "id": str,       # es. "ORD-2024-001"
    "date": str,     # ISO date
    "total": float,  # importo in EUR
    "status": str,   # "delivered" | "shipped" | "processing"
    "items": int     # numero articoli
}
```

| Cliente | Ordini | Note |
|---|---|---|
| `C001` | 3 | Premium, spesa media ~250€ |
| `C002` | 1 | Standard, spesa bassa |
| `C003` | 3 | VIP, spesa alta (media ~800€) |

---

### `LOYALTY`

```python
LOYALTY: dict[str, dict]
```

Mappa `customer_id → stato fedeltà`.

Struttura:

```python
{
    "points": int,             # punti accumulati
    "tier": str,               # "Bronze" | "Silver" | "Gold" | "Platinum"
    "redeem_available": int,   # punti riscattabili ora
    "next_tier": str | None,   # None se già Platinum
    "points_needed": int       # punti mancanti al tier successivo (0 se Platinum)
}
```

| Cliente | Tier | Punti |
|---|---|---|
| `C001` | Gold | 1250 |
| `C002` | Bronze | 180 |
| `C003` | Platinum | 8900 |

---

### `SUPPORT`

```python
SUPPORT: dict[str, list[dict]]
```

Mappa `customer_id → lista ticket`.

Struttura di ogni ticket:

```python
{
    "id": str,       # es. "TKT-001"
    "date": str,     # ISO date
    "subject": str,
    "status": str,   # "open" | "closed"
    "rating": int | None  # 1-5, None se ticket aperto
}
```

| Cliente | Ticket | Note |
|---|---|---|
| `C001` | 2 | Tutti chiusi, rating medio 4.5 |
| `C002` | 0 | Nessun ticket |
| `C003` | 2 | 1 aperto (rating None), 1 chiuso (rating 3) |

---

### `RECOMMENDATIONS`

```python
RECOMMENDATIONS: dict[str, list[dict]]
```

Mappa `segment → lista prodotti raccomandati`. I prodotti sono associati al **segmento**, non al singolo cliente.

Struttura di ogni prodotto:

```python
{
    "id": str,      # es. "PROD-A"
    "name": str,
    "price": float, # prezzo in EUR
    "score": float  # affinità 0.0-1.0
}
```

| Segmento | Prodotti | Range prezzi |
|---|---|---|
| `premium` | 2 | 189€ – 299€ |
| `standard` | 2 | 15€ – 60€ |
| `vip` | 3 | 249€ – 1899€ |

---

## Endpoint

### `GET /health`

```python
async def health() -> dict
```

Health check del servizio.

**Risposta:**

```json
{"status": "ok", "service": "mock-api"}
```

---

### `GET /customers/{customer_id}`

```python
async def get_customer(customer_id: str) -> dict
```

Restituisce i dati anagrafici del cliente.

**Latenza simulata:** 50–150ms

**Risposta (200):**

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

**Risposta (404):** `{"detail": "Customer {id} not found"}`

---

### `GET /customers/{customer_id}/orders`

```python
async def get_orders(customer_id: str, limit: int = 10) -> dict
```

Restituisce lo storico ordini, con limite opzionale.

**Parametri query:**

| Parametro | Tipo | Default | Descrizione |
|---|---|---|---|
| `limit` | `int` | `10` | Numero massimo di ordini restituiti |

**Latenza simulata:** 100–250ms

**Risposta (200):**

```json
{
  "customer_id": "C001",
  "total": 3,
  "orders": [ {...}, {...}, {...} ]
}
```

---

### `GET /customers/{customer_id}/loyalty`

```python
async def get_loyalty(customer_id: str) -> dict
```

Restituisce lo stato del programma fedeltà.

**Latenza simulata:** 50–200ms

**Risposta (200):**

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

---

### `GET /customers/{customer_id}/support`

```python
async def get_support(customer_id: str) -> dict
```

Restituisce lo storico ticket con statistiche aggregate.

**Latenza simulata:** 100–300ms

**Calcolo `avg_rating`:**

```python
avg_rating = sum(t["rating"] for t in tickets if t["rating"]) / max(1, sum(1 for t in tickets if t["rating"]))
```

I ticket con `rating=None` (aperti) sono esclusi dalla media.

**Risposta (200):**

```json
{
  "customer_id": "C001",
  "total_tickets": 2,
  "open_tickets": 0,
  "avg_rating": 4.5,
  "tickets": [ {...}, {...} ]
}
```

---

### `GET /customers/{customer_id}/recommendations`

```python
async def get_recommendations(customer_id: str) -> dict
```

Restituisce i prodotti raccomandati in base al segmento del cliente.

**Latenza simulata:** 150–350ms (l'endpoint più lento — simula un recommendation engine)

**Logica:** `segment = CUSTOMERS[customer_id]["segment"]` → `RECOMMENDATIONS[segment]`

**Risposta (200):**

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

---

## Latenze simulate

Le latenze sono progettate per rendere evidente il vantaggio del parallel execution:

| Endpoint | Min | Max | Motivo |
|---|---|---|---|
| `/customers/{id}` | 50ms | 150ms | CRM veloce |
| `/orders` | 100ms | 250ms | DB query |
| `/loyalty` | 50ms | 200ms | Cache parziale |
| `/support` | 100ms | 300ms | Full text search |
| `/recommendations` | 150ms | 350ms | ML inference simulata |

**Latenza seriale stimata:** ~1.250ms
**Latenza parallela stimata:** ~350ms (solo il max)
