"""
Audit Agent — Approvazione Note Spese con Extended Thinking.

Innovazioni rispetto ai PoC precedenti:
  - Extended Thinking: Claude espone il processo di ragionamento interno
  - Audit trail persistente: ogni sessione è registrata in memoria
  - Nuovi SSE events: extended_thinking, audit_entry
  - Endpoint /audit/log per ispezionare le sessioni passate
"""

import asyncio
import time
import uuid
import logging
from datetime import datetime, timezone
from typing import AsyncGenerator

import anthropic
from langchain_anthropic import ChatAnthropic
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

from config import settings
from tools import ALL_TOOLS

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """Sei un agente di audit aziendale responsabile della valutazione e approvazione delle note spese.

## Processo obbligatorio di verifica (SEQUENZA FISSA):
1. **Recupera la nota spese** con get_expense_report → ottieni importo, categoria, ricevuta, dipartimento
2. **Profilo richiedente** con get_employee_profile → verifica identità e limite approvazione
3. **Policy aziendale** con get_company_policy (usa la categoria della nota spese) → ottieni soglie e regole
4. **Budget dipartimentale** con check_department_budget (usa il dipartimento della nota spese) → verifica disponibilità

## Criteri di decisione (dopo aver raccolto TUTTI i dati):

### APPROVA (approve_expense) se:
- Importo ≤ max_amount della policy
- Ricevuta allegata (receipt_attached = true) se richiesta dalla policy
- Budget dipartimentale disponibile (available > importo)
- Nessun altro flag critico

### SCALA (escalate_to_manager) se:
- Importo > escalate_above della policy → escalation al manager
- Ricevuta mancante (receipt_attached = false) quando richiesta → richiesta integrazione
- Budget esaurito (is_exhausted = true) → escalation al responsabile budget
- Importo > €1000 con categoria hardware → escalation al CTO

### ESCALATION LIVELLI:
- 'manager': per superamento soglia standard
- 'director': per importi oltre €2000
- 'vp': per importi oltre €5000
- 'cto': per hardware > €1000 o importi oltre €10000

## Formato risposta finale strutturata:
```
**DATI RACCOLTI:**
- Nota spese: [ID] - [importo] EUR - [categoria]
- Richiedente: [nome] ([ruolo])
- Policy [categoria]: max €[max] - ricevuta [sì/no]
- Budget [dept]: disponibile €[X] / annuale €[Y] ([%] utilizzato)

**ANALISI CRITERI:**
- Importo vs policy: [CONFORME/NON CONFORME] (€[importo] vs max €[soglia])
- Ricevuta: [PRESENTE/ASSENTE] - [RICHIESTA/NON RICHIESTA]
- Budget: [DISPONIBILE/ESAURITO] (€[disponibile] residui)

**DECISIONE: [APPROVATA / ESCALATA / INTEGRAZIONE RICHIESTA]**
Motivazione: [spiegazione concisa]
[ID approvazione o escalation]
```

Sii preciso, cita sempre i dati numerici esatti. Il tuo audit trail deve essere verificabile."""


# ─── Audit Store in-memory ─────────────────────────────────────────────────────

_audit_sessions: dict[str, dict] = {}


def _get_all_sessions_summary() -> list[dict]:
    """Restituisce un riepilogo di tutte le sessioni (senza i dettagli completi)."""
    return [
        {
            "session_id": sid,
            "query": s["query"],
            "started_at": s["started_at"],
            "completed_at": s.get("completed_at"),
            "decision": s.get("decision"),
            "expense_id": s.get("expense_id"),
            "entries_count": len(s.get("entries", [])),
            "elapsed_ms": s.get("elapsed_ms"),
        }
        for sid, s in _audit_sessions.items()
    ]


def get_session(session_id: str) -> dict | None:
    return _audit_sessions.get(session_id)


# ─── AuditAgent ───────────────────────────────────────────────────────────────

class AuditAgent:
    def __init__(self):
        # OBBLIGATORIO temperature=1 per extended thinking
        self.llm = ChatAnthropic(
            model=settings.AGENT_MODEL,
            anthropic_api_key=settings.ANTHROPIC_API_KEY,
            temperature=1,
            max_tokens=16000,
            thinking={"type": "enabled", "budget_tokens": settings.THINKING_BUDGET},
        )
        self.llm_with_tools = self.llm.bind_tools(ALL_TOOLS)
        self.tools_map = {t.name: t for t in ALL_TOOLS}

    async def _invoke_with_retry(self, messages, max_retries: int = 5, base_delay: float = 2.0):
        """Invoke LLM con exponential backoff su errori 529 (API overload)."""
        for attempt in range(max_retries):
            try:
                return await self.llm_with_tools.ainvoke(messages)
            except anthropic.InternalServerError as e:
                if e.status_code == 529 and attempt < max_retries - 1:
                    delay = base_delay * (2 ** attempt)
                    logger.warning(f"API overloaded (529), retry {attempt+1}/{max_retries} in {delay:.1f}s")
                    await asyncio.sleep(delay)
                else:
                    raise

    async def _execute_tool(self, tool_call: dict) -> str:
        """Esegue un singolo tool call e restituisce il risultato come stringa."""
        tool_name = tool_call["name"]
        tool_args = tool_call["args"]
        logger.info(f"Executing tool: {tool_name} args={tool_args}")
        if tool_name not in self.tools_map:
            return f"Tool '{tool_name}' non trovato"
        try:
            result = await self.tools_map[tool_name].ainvoke(tool_args)
            return str(result)
        except Exception as e:
            logger.error(f"Tool {tool_name} failed: {e}")
            return f"Errore nell'esecuzione di {tool_name}: {str(e)}"

    def _parse_content(self, response) -> tuple[str, str]:
        """
        Estrae thinking blocks e testo dalla risposta LLM.
        Restituisce (thinking, text).
        """
        thinking, text = "", ""
        content = response.content

        if isinstance(content, str):
            return "", content.strip()

        if isinstance(content, list):
            for block in content:
                if isinstance(block, dict):
                    btype = block.get("type", "")
                    if btype == "thinking":
                        thinking += block.get("thinking", "")
                    elif btype == "text":
                        text += block.get("text", "")
                elif hasattr(block, "type"):
                    # Oggetti LangChain wrappati
                    btype = getattr(block, "type", "")
                    if btype == "thinking":
                        thinking += getattr(block, "thinking", "")
                    elif btype == "text":
                        text += getattr(block, "text", "")

        return thinking.strip(), text.strip()

    async def run_stream(self, query: str) -> AsyncGenerator[dict, None]:
        """
        Async generator per SSE streaming.

        Emette eventi:
          start           → avvio sessione
          thinking        → Claude sta elaborando (spinner)
          extended_thinking → blocco di pensiero esteso (viola)
          reasoning       → testo di ragionamento strutturato
          tool_start      → tool in esecuzione
          tool_done       → tool completato con risultato
          audit_entry     → snapshot step corrente per audit trail
          complete        → risposta finale con session_id e audit_url
          error           → errore
        """
        start_time = time.time()
        session_id = str(uuid.uuid4())[:8]

        # Inizializza sessione audit
        _audit_sessions[session_id] = {
            "session_id": session_id,
            "query": query,
            "started_at": datetime.now(timezone.utc).isoformat(),
            "entries": [],
            "decision": None,
            "expense_id": None,
            "elapsed_ms": None,
            "completed_at": None,
        }

        messages = [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=query),
        ]

        yield {"type": "start", "query": query, "session_id": session_id}

        iteration = 0
        response = None

        while iteration < 10:
            iteration += 1
            yield {"type": "thinking", "iteration": iteration}

            response = await self._invoke_with_retry(messages)
            messages.append(response)

            thinking, text = self._parse_content(response)

            # Emetti extended thinking se presente
            if thinking:
                yield {
                    "type": "extended_thinking",
                    "content": thinking,
                    "iteration": iteration,
                }

            # Emetti reasoning se presente e ci sono tool da chiamare
            if text and response.tool_calls:
                yield {"type": "reasoning", "text": text, "iteration": iteration}

            if not response.tool_calls:
                if text:
                    yield {"type": "reasoning", "text": text, "iteration": iteration}
                break

            # Prepara entry audit per questo step
            audit_entry = {
                "step": iteration,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "extended_thinking": thinking[:2000] if thinking else "",
                "reasoning": text,
                "tools": [],
            }

            # Emetti tool_start per ogni tool
            for tc in response.tool_calls:
                yield {
                    "type": "tool_start",
                    "tool": tc["name"],
                    "args": tc["args"],
                    "iteration": iteration,
                }

            # Esecuzione parallela di tutti i tool nello stesso step
            tool_results = await asyncio.gather(*[
                self._execute_tool(tc) for tc in response.tool_calls
            ])

            for tc, result in zip(response.tool_calls, tool_results):
                messages.append(ToolMessage(content=result, tool_call_id=tc["id"]))

                # Aggiungi alla entry audit
                audit_entry["tools"].append({
                    "name": tc["name"],
                    "args": tc["args"],
                    "result": result[:500],
                })

                yield {
                    "type": "tool_done",
                    "tool": tc["name"],
                    "args": tc["args"],
                    "result": result[:800],
                    "iteration": iteration,
                }

            # Persisti entry audit nella sessione
            _audit_sessions[session_id]["entries"].append(audit_entry)

            # Emetti evento audit_entry per il pannello destro della UI
            yield {
                "type": "audit_entry",
                "session_id": session_id,
                "step": iteration,
                "entry": audit_entry,
            }

        # Finalizza sessione
        elapsed_ms = int((time.time() - start_time) * 1000)
        final_thinking, final_text = self._parse_content(response) if response else ("", "")

        # Estrae decisione dalla risposta finale
        decision = "unknown"
        if final_text:
            ft_upper = final_text.upper()
            if "APPROVATA" in ft_upper:
                decision = "approved"
            elif "ESCALATA" in ft_upper or "ESCALA" in ft_upper:
                decision = "escalated"
            elif "INTEGRAZIONE" in ft_upper:
                decision = "integration_required"

        _audit_sessions[session_id].update({
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "decision": decision,
            "elapsed_ms": elapsed_ms,
            "final_answer": final_text,
        })

        yield {
            "type": "complete",
            "answer": final_text,
            "session_id": session_id,
            "elapsed_ms": elapsed_ms,
            "audit_entries": len(_audit_sessions[session_id]["entries"]),
            "audit_url": f"/audit/log/{session_id}",
            "decision": decision,
            "success": bool(final_text),
        }
