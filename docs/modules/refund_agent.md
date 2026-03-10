# Modulo: `refund-agent/agent.py`

Implementa `RefundAgent`, l'agente LangChain che dimostra **Task Decomposition** autonoma per l'elaborazione di rimborsi ordini.

La differenza concettuale rispetto a `CustomerProfileAgent` è che qui l'agente non riceve una lista di step fissi da eseguire sempre: riceve un obiettivo ad alto livello ("Rimborsa l'ordine X") e deve **pianificare**, **decidere** e **adattare** il piano in base all'esito di ogni sotto-task.

---

## Costante: `SYSTEM_PROMPT`

```python
SYSTEM_PROMPT: str
```

Il system prompt è la leva principale che abilita la **Task Decomposition**. A differenza del Customer Profile Agent (che descrive 4 step obbligatori in sequenza fissa), questo prompt:

1. **Descrive l'obiettivo** senza prescrivere il percorso esatto
2. **Definisce i sotto-task possibili** e le **condizioni di attivazione** di ciascuno
3. **Specifica le regole di stop** — quando l'agente deve interrompere il piano
4. **Richiede documentazione del ragionamento** nel JSON finale

### Struttura della Task Decomposition nel prompt

```
SOTTO-TASK 1 — Verifica Eleggibilità → check_order_status
  CONDIZIONE: sempre, è il primo step
  STOP SE: found=false OPPURE eligible_for_refund=false

SOTTO-TASK 2 — Calcolo Rimborso → calculate_refund_amount
  CONDIZIONE: SOLO se sotto-task 1 ha esito positivo
  INPUT: usa i valori (amount, days_since_delivery) dal risultato del sotto-task 1

SOTTO-TASK 3 — Elaborazione Pagamento → process_refund_payment
  CONDIZIONE: SOLO se sotto-task 2 completato con successo
  STOP SE: payment gateway ritorna success=false
```

Questa struttura condizionale nel prompt è ciò che consente all'agente di prendere **decisioni autonome**: non esegue meccanicamente tutti i tool, ma valuta ogni risultato e sceglie se proseguire.

---

## Classe: `RefundAgent`

```python
class RefundAgent:
```

Agente agentico che orchestra l'elaborazione di rimborsi tramite task decomposition. Mantiene un'istanza singleton nella FastAPI app (vedi `main.py:get_agent()`).

### Costruttore

```python
def __init__(self) -> None
```

**Operazioni:**
1. Crea un `ChatAnthropic` con `temperature=0` (output deterministico)
2. Chiama `.bind_tools(ALL_TOOLS)` — 3 tool disponibili
3. Costruisce `tools_map: dict[str, BaseTool]` per lookup O(1)

**Dipendenze:**
- `settings.AGENT_MODEL` — modello Claude (es. `claude-opus-4-6`)
- `settings.ANTHROPIC_API_KEY` — chiave API Anthropic
- `ALL_TOOLS` da `tools.py`

---

### Metodo: `_invoke_with_retry`

```python
async def _invoke_with_retry(self, messages, max_retries: int = 5, base_delay: float = 2.0)
```

Invoca il LLM con retry esponenziale su errori `529 Overloaded`.

**Strategia di backoff:** `delay = base_delay * (2 ** attempt)` → 2s, 4s, 8s, 16s, 32s

Identica all'implementazione in `CustomerProfileAgent`.

---

### Metodo: `_execute_tool`

```python
async def _execute_tool(self, tool_call: dict) -> str
```

Esegue un singolo tool e ritorna il risultato serializzato come stringa. Non propaga mai eccezioni verso l'agente.

---

### Metodo: `_extract_text`

```python
def _extract_text(self, response) -> str
```

Estrae il testo di ragionamento dalla risposta LLM, escludendo i `tool_use` content blocks.

**Comportamento per tipo di `response.content`:**

| Tipo | Comportamento |
|---|---|
| `str` | Ritorna la stringa strippata |
| `list[dict]` | Filtra i blocchi con `"type": "text"`, concatena |
| Altro | Ritorna stringa vuota |

Questo metodo è fondamentale per il Refund Agent perché Claude, quando usa tool calling, spesso include testo prima dei tool_calls — questo testo è il **ragionamento di pianificazione** che viene emesso come evento SSE `reasoning`.

**Esempio di risposta LLM che attiva il reasoning:**

```
response.content = [
    {"type": "text", "text": "Piano: verifico stato ordine, poi calcolo importo rimborso, infine processo il pagamento."},
    {"type": "tool_use", "name": "check_order_status", "input": {"order_id": "ORD-REFUND-OK"}}
]
```

`_extract_text` ritorna: `"Piano: verifico stato ordine, poi calcolo importo rimborso, infine processo il pagamento."`

---

### Metodo: `_parse_result`

```python
def _parse_result(self, text: str) -> dict | None
```

Prova a parsare il JSON dalla risposta testuale finale dell'agente.

**Pattern tentati in ordine:**

```python
r'```json\s*(.*?)\s*```'   # JSON in code block markdown
r'```\s*(\{.*?\})\s*```'   # JSON in generic code block
r'(\{.*\})'                 # JSON grezzo inline
```

Ritorna il primo parse riuscito, `None` se tutti falliscono.

---

### Metodo: `run`

```python
async def run(self, order_id: str) -> dict
```

Esegue l'agente in modalità sincrona.

**Ritorna:**

```python
{
    "order_id": str,
    "success": bool,
    "result": dict | None,       # JSON parsato dalla risposta finale
    "raw_response": str | None,  # testo grezzo se parsing fallisce
    "execution_meta": {
        "iterations": int,
        "elapsed_ms": int,
        "model": str
    }
}
```

---

### Metodo: `run_stream`

```python
async def run_stream(self, order_id: str) -> AsyncGenerator[dict, None]
```

Esegue l'agente in modalità SSE streaming.

**Sequenza eventi emessi:**

| Ordine | Evento | Condizione | Campi |
|---|---|---|---|
| 1 | `start` | Sempre, prima del loop | `order_id` |
| 2 | `thinking` | Prima di ogni chiamata LLM | `iteration` |
| 3 | `reasoning` | Se `_extract_text(response)` non vuoto E `response.tool_calls` presente | `text`, `iteration` |
| 4 | `tool_start` | Per ogni tool_call nella risposta | `tool`, `args`, `iteration` |
| 5 | `tool_done` | Dopo l'esecuzione di ogni tool | `tool`, `result` (max 600 char), `iteration` |
| — | `reasoning` | Se `_extract_text` non vuoto E nessun tool_call (risposta finale) | `text`, `iteration` |
| N | `complete` | Fine loop | `result`, `elapsed_ms`, `success` |

**Logica dell'evento `reasoning` (dettaglio):**

```python
reasoning = self._extract_text(response)

if reasoning and response.tool_calls:
    # Ragionamento prima dei tool → emetti PRIMA dei tool_start
    yield {"type": "reasoning", "text": reasoning}

if not response.tool_calls:
    # Risposta finale con solo testo → emetti il reasoning finale
    if reasoning:
        yield {"type": "reasoning", "text": reasoning}
    break
```

Questa logica garantisce che il ragionamento dell'agente venga sempre emesso nel momento corretto del flusso SSE.

---

## Differenze rispetto a `CustomerProfileAgent`

| Aspetto | CustomerProfileAgent | RefundAgent |
|---|---|---|
| Obiettivo | Raccogliere dati da N servizi | Eseguire 1 operazione transazionale |
| Tool execution | Parallela (`asyncio.gather` all'interno del loop) | Sequenziale (1 tool per iterazione) |
| Stop conditions | Solo "cliente non trovato" | Multiple: non trovato, non idoneo, gateway fail |
| Evento `reasoning` | Non emesso | Emesso ogni volta che il LLM ha testo di pianificazione |
| Mock data | Chiama mock-api via HTTP | Embedded in `tools.py` |
| Output | Profilo JSON completo con insights | Risultato transazione con piano di esecuzione |

---

## Relazioni tra moduli

```
main.py
  └── get_agent() → RefundAgent (singleton)
        ├── usa ChatAnthropic (langchain-anthropic)
        ├── usa ALL_TOOLS ← tools.py
        └── usa settings ← config.py
```
