# Modulo: `agent-service/config.py`

Gestione della configurazione dell'Agent Service tramite `pydantic-settings`.

---

## Classe: `Settings`

```python
class Settings(BaseSettings):
```

Raccoglie le variabili d'ambiente necessarie all'Agent Service. Usa `pydantic-settings` che legge automaticamente le variabili dal file `.env` (nella root del progetto) e dall'ambiente di sistema.

**Priorità di risoluzione (dalla più alta alla più bassa):**
1. Variabile d'ambiente di sistema (es. `export ANTHROPIC_API_KEY=...`)
2. File `.env` nella root del progetto
3. Valore di default definito nel campo

### Campi

| Campo | Tipo | Default | Obbligatorio | Descrizione |
|---|---|---|---|---|
| `ANTHROPIC_API_KEY` | `str` | — | **sì** | Chiave API Anthropic. Senza di essa il servizio crasha all'avvio |
| `MOCK_API_URL` | `str` | `"http://mock-api:8001"` | no | URL base del Mock API service. In Docker usa il hostname del container; in locale cambiare in `http://localhost:8001` |
| `AGENT_MODEL` | `str` | `"claude-opus-4-6"` | no | Modello Claude da usare. Deve supportare tool calling |
| `LOG_LEVEL` | `str` | `"INFO"` | no | Livello di logging. Valori: `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` |

### Configurazione interna

```python
class Config:
    env_file = ".env"
```

Indica a pydantic-settings di caricare il file `.env` dalla working directory corrente. In Docker, la working directory è `/app` — ma il file `.env` viene iniettato come variabile d'ambiente tramite `docker-compose.yml`, non come file.

---

## Istanza globale

```python
settings = Settings()
```

Istanza singleton creata al momento dell'import del modulo. Tutti gli altri moduli importano `settings` direttamente:

```python
from config import settings

# Utilizzo in agent.py
self.llm = ChatAnthropic(
    model=settings.AGENT_MODEL,
    anthropic_api_key=settings.ANTHROPIC_API_KEY,
)

# Utilizzo in tools.py
def make_client():
    return httpx.AsyncClient(base_url=settings.MOCK_API_URL, timeout=10.0)

# Utilizzo in main.py
level=getattr(logging, settings.LOG_LEVEL)
```

**Nota:** se `ANTHROPIC_API_KEY` non è presente nell'ambiente, pydantic-settings solleva `ValidationError` al momento dell'import — il container si avvierà e terminerà immediatamente con un errore leggibile.

---

## Configurazione locale (sviluppo senza Docker)

Creare un file `.env` nella directory `agent-service/`:

```env
ANTHROPIC_API_KEY=sk-ant-...
MOCK_API_URL=http://localhost:8001
AGENT_MODEL=claude-opus-4-6
LOG_LEVEL=DEBUG
```

Poi avviare i servizi separatamente:

```bash
# Terminale 1 — Mock API
cd mock-api
pip install fastapi uvicorn
uvicorn main:app --port 8001 --reload

# Terminale 2 — Agent Service
cd agent-service
pip install -r requirements.txt
uvicorn main:app --port 8000 --reload
```
