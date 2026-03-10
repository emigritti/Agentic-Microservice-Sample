# Modulo: `agent-service/agent.py`

Implementa l'agente LangChain che orchestra il recupero e la sintesi del profilo cliente.

---

## Costante: `SYSTEM_PROMPT`

```python
SYSTEM_PROMPT: str
```

Stringa di sistema passata come primo messaggio ad ogni esecuzione. Definisce:

1. La **strategia di esecuzione** in 4 step obbligatori (anagrafica → dati paralleli → raccomandazioni → sintesi)
2. Le **istruzioni di fallback** da seguire se `fetch_customer_data_parallel` restituisce errori parziali
3. Lo **schema JSON** atteso per la risposta finale, con sezioni `profile`, `insights` ed `execution`

Il system prompt è la principale leva di controllo sul comportamento dell'agente: modificarlo cambia l'ordine dei tool call e il formato dell'output senza toccare il codice Python.

---

## Classe: `CustomerProfileAgent`

```python
class CustomerProfileAgent:
```

Agente agentico che utilizza Claude (via LangChain) per costruire profili cliente completi. Mantiene un'istanza singleton nella FastAPI app (vedi `main.py:get_agent()`).

### Costruttore

```python
def __init__(self) -> None
```

Inizializza il modello LLM e lega i tool disponibili.

**Operazioni:**
1. Crea un `ChatAnthropic` con `temperature=0` (output deterministico)
2. Chiama `.bind_tools(ALL_TOOLS)` per ottenere `llm_with_tools` — il modello già configurato con lo schema dei tool
3. Costruisce `tools_map: dict[str, BaseTool]` per lookup O(1) durante l'esecuzione

**Dipendenze:**
- `settings.AGENT_MODEL` — nome del modello Claude (es. `claude-opus-4-6`)
- `settings.ANTHROPIC_API_KEY` — chiave API Anthropic
- `ALL_TOOLS` — lista di tool importata da `tools.py`

---

### Metodo: `_execute_tool`

```python
async def _execute_tool(self, tool_call: dict) -> str
```

Esegue un singolo tool call e restituisce il risultato serializzato come stringa.

**Parametri:**

| Parametro | Tipo | Descrizione |
|---|---|---|
| `tool_call` | `dict` | Oggetto tool call da LangChain con chiavi `name`, `args`, `id` |

**Ritorna:** `str` — risultato del tool serializzato (via `str(result)`), oppure messaggio d'errore se il tool non esiste o lancia un'eccezione.

**Comportamento:**
- Se `tool_call["name"]` non è in `tools_map`, ritorna `"Tool '{name}' non trovato"` senza sollevare eccezione
- Usa `tool_fn.ainvoke(tool_args)` — compatibile con tool sia sync che async
- In caso di eccezione loggga l'errore e ritorna una stringa descrittiva (non risolve l'eccezione)

**Note:** Questo metodo è `private` (prefisso `_`). Viene chiamato internamente da `run()` e `run_stream()` tramite `asyncio.gather`.

---

### Metodo: `run`

```python
async def run(self, customer_id: str) -> dict
```

Esegue l'agente in modalità **sincrona** (attende il completamento prima di ritornare).

**Parametri:**

| Parametro | Tipo | Descrizione |
|---|---|---|
| `customer_id` | `str` | Identificatore cliente (es. `"C001"`) |

**Ritorna:** `dict` con la seguente struttura:

```python
{
    "customer_id": str,
    "success": bool,          # True se il JSON è stato estratto con successo
    "profile": dict | None,   # profilo JSON parsato, None se parsing fallisce
    "raw_response": str | None,  # testo grezzo LLM se profile è None
    "execution_meta": {
        "iterations": int,    # numero di iterazioni dell'agentic loop
        "steps": list[dict],  # lista step con tools_called e parallel flag
        "elapsed_ms": int,    # durata totale in millisecondi
        "model": str          # modello usato
    }
}
```

**Agentic loop:**

```
while iteration < max_iterations (10):
    response = await llm_with_tools.ainvoke(messages)
    messages.append(response)

    if not response.tool_calls:
        break   ← risposta finale

    tool_results = await asyncio.gather(*[_execute_tool(tc) for tc in response.tool_calls])

    for tc, result in zip(response.tool_calls, tool_results):
        messages.append(ToolMessage(content=result, tool_call_id=tc["id"]))
```

**Parsing del JSON finale:** regex `r'\{.*\}'` con `re.DOTALL` sull'ultimo `response.content`. Se il parsing fallisce, `success=False` e `profile=None`.

**Eccezioni:** non catturate — si propagano all'endpoint FastAPI che le converte in `HTTP 500`.

---

### Metodo: `run_stream`

```python
async def run_stream(self, customer_id: str) -> AsyncGenerator[dict, None]
```

Esegue l'agente in modalità **streaming SSE**. Async generator che emette eventi `dict` durante tutta l'esecuzione.

**Parametri:**

| Parametro | Tipo | Descrizione |
|---|---|---|
| `customer_id` | `str` | Identificatore cliente |

**Genera eventi del tipo:**

| `type` | Quando | Campi aggiuntivi |
|---|---|---|
| `start` | Prima dell'agentic loop | `customer_id` |
| `thinking` | Prima di ogni chiamata LLM | `iteration` |
| `tool_start` | Quando il LLM richiede un tool | `tool`, `args`, `parallel`, `iteration` |
| `tool_done` | Dopo l'esecuzione del tool | `tool`, `result` (troncato a 800 char), `iteration` |
| `complete` | Fine agentic loop | `profile`, `elapsed_ms`, `success` |
| `error` | Solo in caso di eccezione nel generator | `message` |

**Differenze rispetto a `run()`:**
- Emette `tool_start` per ogni tool call **prima** dell'esecuzione parallela
- Emette `tool_done` per ogni tool call **dopo** l'esecuzione parallela
- L'ordine degli eventi `tool_start`/`tool_done` è quello della lista `response.tool_calls`, non necessariamente di completamento (l'esecuzione è parallela)
- Il campo `result` in `tool_done` è troncato a 800 caratteri per non sovraccaricare la SSE

**Utilizzo in `main.py`:**

```python
async def generate():
    async for event in agent.run_stream(customer_id):
        yield f"data: {json.dumps(event)}\n\n"

return StreamingResponse(generate(), media_type="text/event-stream")
```

---

## Relazioni tra moduli

```
main.py
  └── get_agent() → CustomerProfileAgent (singleton)
        ├── usa ChatAnthropic (langchain-anthropic)
        ├── usa ALL_TOOLS ← tools.py
        └── usa settings ← config.py
```
