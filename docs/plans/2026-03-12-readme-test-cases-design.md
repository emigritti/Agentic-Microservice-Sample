# Design — README-TESTS.md per ogni agente

**Data:** 2026-03-12
**Autore:** Claude Code (assistito da Anthropic)
**Stato:** Approvato

---

## Obiettivo

Creare un file `README-TESTS.md` in ogni directory agente del repository, che documenti in modo strutturato e uniforme:

- Il tool AI utilizzato (modello Claude, configurazione LangChain, Extended Thinking se presente)
- Perché e come è stato utilizzato (pattern agentico, bind_tools, retry strategy)
- Il flusso dettagliato di funzionamento dell'agente (agentic loop, SSE events)
- L'architettura del servizio
- Come utilizza le API (Anthropic API + mock API downstream)
- Ogni scenario di test con scheda tecnica fissa

---

## Scope

6 file da creare, uno per directory:

| File | Agente | Scenari |
|------|--------|---------|
| `agent-service/README-TESTS.md` | Customer Profile Agent (P.1) | 4 clienti test |
| `refund-agent/README-TESTS.md` | Refund Agent (P.2) | 5 scenari |
| `selfheal-agent/README-TESTS.md` | Self-Heal Agent (P.3) | 5 scenari |
| `enterprise-agent/README-TESTS.md` | Enterprise Agent (P.4) | 5 scenari |
| `audit-agent/README-TESTS.md` | Audit Agent (P.5) | 5 scenari |
| `hitl-agent/README-TESTS.md` | HITL Agent (P.6) | 5 scenari |

---

## Struttura uniforme di ogni file

```markdown
# [Nome Agente] — Scenari di Test

## 1. Architettura del servizio
- Stack tecnico
- Dipendenze container
- Porta e endpoint esposti

## 2. Tool AI: configurazione e utilizzo
- Modello: claude-opus-4-6
- Parametri specifici (temperature, max_tokens, thinking)
- Tool LangChain registrati con endpoint API corrispondente
- Pattern agentico (parallel / sequential / self-healing / guardrail + HITL)
- Retry strategy (exponential backoff su errore 529)
- SSE events emessi

## 3. Come funziona l'agentic loop
- Schema testuale del loop (messages → LLM → tool_calls → execute → loop)
- Condizione di uscita

## 4. Scenari di test

### [SCEN-ID] — [Label]
| Campo              | Dettaglio |
|--------------------|-----------|
| Trigger            | curl / parametro di input |
| Tool AI coinvolti  | lista dei @tool LangChain chiamati |
| Flusso LLM         | step 1 → decisione → step 2 → ... |
| API endpoint       | GET /... POST /... |
| SSE events         | sequenza eventi emessi |
| Risultato atteso   | JSON / testo finale |
| Pattern dimostrato | cosa dimostra questo scenario |
```

---

## Linee guida contenuto

### Sezione "Tool AI"
- Citare sempre il parametro `model` da `config.py`
- Per l'Audit Agent: spiegare Extended Thinking (temperature=1, max_tokens=16000, thinking budget)
- Per il HITL Agent: spiegare il meccanismo asyncio.Event + WebSocket
- Indicare il numero di tool registrati con `llm.bind_tools(ALL_TOOLS)`

### Sezione "Agentic Loop"
- Descrivere il while loop con max_iterations=10
- Spiegare il meccanismo messages (SystemMessage → HumanMessage → AIMessage → ToolMessage)
- Per agenti paralleli: spiegare asyncio.gather
- Per agenti sequenziali: spiegare l'esecuzione uno per uno

### Schede scenario
- Ogni scheda deve essere autonoma: leggibile senza contesto precedente
- Il "Flusso LLM" deve descrivere le decisioni del modello (non solo i tool)
- Per scenari di errore/stop: descrivere la condizione di stop e il motivo
- Per Self-Heal: includere il tipo di correzione (retry / fallback / warehouse_fallback / search_fallback)
- Per HITL: includere il livello guardrail (SAFE / ADVISORY / SOFT / HARD) e il meccanismo di pausa

---

## Lingua
Italiano, coerente con la documentazione esistente nel repository.

---

## File da creare
1. `agent-service/README-TESTS.md`
2. `refund-agent/README-TESTS.md`
3. `selfheal-agent/README-TESTS.md`
4. `enterprise-agent/README-TESTS.md`
5. `audit-agent/README-TESTS.md`
6. `hitl-agent/README-TESTS.md`
